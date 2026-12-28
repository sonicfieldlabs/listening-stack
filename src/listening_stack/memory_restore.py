"""Policy-aware bundle and Auditum Record restore; never replace the current store or its ledger."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

CONTRACTS = [
    "earworm/listening-memories/v1",
    "earworm/akousma/v1.6",
    "earworm/akousma/v1.7",
    "earworm/akousma/v1.8",
]

AUDITUM_MIMETYPE = b"application/vnd.auditum+zip"
MAX_LEGACY_BUNDLE_BYTES = 32 * 1024 * 1024
MAX_AUDITUM_BUNDLE_BYTES = 64 * 1024 * 1024


def is_auditum_archive(bundle: Path, payload: bytes) -> bool:
    """Detect an Auditum Record (.auditum) archive by extension or OCF-ZIP mimetype entry."""
    if bundle.suffix.lower() == ".auditum":
        return True
    # auditum/1 §2.3 requires a first, uncompressed mimetype entry with
    # no extra fields. Never parse a central directory just to select a reader.
    return (
        len(payload) >= 38 + len(AUDITUM_MIMETYPE)
        and payload[:4] == b"PK\x03\x04"
        and payload[8:10] == b"\x00\x00"
        and int.from_bytes(payload[18:22], "little") == len(AUDITUM_MIMETYPE)
        and int.from_bytes(payload[22:26], "little") == len(AUDITUM_MIMETYPE)
        and payload[26:30] == b"\x08\x00\x00\x00"
        and payload[30:38] == b"mimetype"
        and payload[38:38 + len(AUDITUM_MIMETYPE)] == AUDITUM_MIMETYPE
    )


def _ledger_sha256(receipts: list[dict[str, Any]]) -> str:
    return hashlib.sha256(
        json.dumps(receipts, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _restore_auditum(
    payload: bytes,
    current_store: Path,
    *,
    verify_signatures: bool = False,
) -> dict[str, Any]:
    if len(payload) > MAX_AUDITUM_BUNDLE_BYTES:
        raise ValueError("Restore Auditum archive exceeds 64 MiB")
    try:
        from akousma import AkousmataStore
    except ImportError as exc:
        raise RuntimeError(
            "Restore requires the installed Akousmata/Earworm core environment"
        ) from exc

    if not all(hasattr(AkousmataStore, name) for name in (
        "put_auditum", "verified_auditum", "_auditum_tombstone_registry",
    )):
        raise RuntimeError(
            "Restoring .auditum archives requires akousma>=0.12.0 with transactional "
            "Auditum support and a persistent forgetting ledger"
        )
    from akousma.auditum_bridge import auditum_summary_for_index

    try:
        from akousmata_app.auditum_io import import_auditum
    except ModuleNotFoundError as exc:
        if exc.name not in {"akousmata_app", "akousmata_app.auditum_io"}:
            raise
        import_auditum = None

    # Both importers delegate to put_auditum. Its nested savepoint stages
    # objects and the canonical record, overlays, cuts and revocations until
    # the outer transaction validates the ledger and commits.
    with AkousmataStore(current_store) as store, store.conn:
        store.conn.execute("BEGIN IMMEDIATE")
        before = store.forgetting_receipts()
        preview = auditum_summary_for_index(
            payload, verify_signatures=verify_signatures,
            registry=store._auditum_tombstone_registry(),
        )
        genesis_id = preview["genesis_id"]
        akousma_id = preview.get("akousma_id")
        previous = store.get_auditum(genesis_id)
        outcome = "imported"
        if previous:
            outcome = "reused" if previous["archive_sha256"] == preview["archive_sha256"] else "updated"

        if import_auditum is not None:
            receipt = import_auditum(
                store, payload, verify_signatures=verify_signatures, import_akousma=True,
            )
        else:
            stored = store.put_auditum(
                payload, verify_signatures=verify_signatures, import_akousma=True,
            )
            receipt = {
                "contract": "akousma/auditum-store-import/v1",
                "imported": True,
                "genesis_id": stored["genesis_id"],
                "akousma_id": stored.get("akousma_id"),
                "is_sfl_akousma": bool(stored.get("is_sfl_akousma")),
                "projection": stored["projection"],
                "profiles": list(stored.get("profiles") or []),
                "layer_count": stored.get("layer_count", 0),
                "signatures_verified": stored.get("signatures_verified"),
                "archive_sha256": stored["archive_sha256"],
                "summary": stored,
            }
        if receipt["genesis_id"] != genesis_id or receipt["archive_sha256"] != preview["archive_sha256"]:
            raise RuntimeError("Restored snapshot differs from verified input")
        after = store.forgetting_receipts()
        by_id = {r["receipt_id"]: r for r in after}
        if any(by_id.get(r["receipt_id"]) != r for r in before):
            raise RuntimeError("Current forgetting ledger changed unexpectedly")

    return {
        "contract": "listening-stack/memory-restore/v1",
        "source_format": "auditum/1",
        "genesis_id": genesis_id,
        "akousma_id": akousma_id,
        "is_sfl_akousma": bool(preview.get("is_sfl_akousma")),
        "outcome": outcome,
        "import_receipt": receipt,
        "current_ledger_preserved": True,
        "current_ledger_sha256": _ledger_sha256(after),
        "database_replaced": False,
        "runtime_rollback": "Use the prior pinned runtime; records and current revocations are not rolled back",
    }


def restore(
    bundle: Path,
    current_store: Path,
    *,
    supported_contracts=None,
    verify_signatures: bool = False,
):
    bundle = Path(bundle)
    current_store = Path(current_store).expanduser().resolve()
    if not (current_store / "index.sqlite").is_file():
        raise ValueError(
            "Select the current initialized store, including its forgetting ledger"
        )

    with bundle.open("rb") as source:
        payload = source.read(MAX_AUDITUM_BUNDLE_BYTES + 1)
    if len(payload) > MAX_AUDITUM_BUNDLE_BYTES:
        raise ValueError("Restore archive exceeds 64 MiB")

    if is_auditum_archive(bundle, payload):
        return _restore_auditum(
            payload,
            current_store,
            verify_signatures=verify_signatures,
        )

    if len(payload) > MAX_LEGACY_BUNDLE_BYTES:
        raise ValueError("Restore bundle exceeds 32 MiB")
    try:
        from akousma import AkousmataStore
        from akousmata_app.bundles import import_bundle
    except ImportError as exc:
        raise RuntimeError(
            "Restore requires the installed Akousmata/Earworm core environment"
        ) from exc
    with AkousmataStore(current_store) as store:
        before = store.forgetting_receipts()
        receipt = import_bundle(
            store,
            payload,
            supported_contracts=CONTRACTS if supported_contracts is None else supported_contracts,
        )
        after = store.forgetting_receipts()
        if not {r["receipt_id"] for r in before} <= {r["receipt_id"] for r in after}:
            raise RuntimeError("Current forgetting ledger changed unexpectedly")
    return {
        "contract": "listening-stack/memory-restore/v1",
        "import_receipt": receipt,
        "current_ledger_preserved": True,
        "current_ledger_sha256": _ledger_sha256(after),
        "database_replaced": False,
        "runtime_rollback": "Use the prior pinned runtime; records and current revocations are not rolled back",
    }
