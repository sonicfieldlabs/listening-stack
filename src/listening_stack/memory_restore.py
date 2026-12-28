"""Policy-aware bundle and Auditum Record restore; never replace the current store or its ledger."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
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
    # Fast fixed-offset auditum/1 magic check (§2.3: offset 0 PK\x03\x04, 30 mimetype, 38 value)
    if (
        len(payload) >= 65
        and payload[:4] == b"PK\x03\x04"
        and payload[30:38] == b"mimetype"
        and payload[38:65] == AUDITUM_MIMETYPE
    ):
        return True
    if payload[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(payload)) as zf:
                names = zf.namelist()
                if names and names[0] == "mimetype":
                    info = zf.getinfo("mimetype")
                    if info.file_size == len(AUDITUM_MIMETYPE) and zf.read("mimetype") == AUDITUM_MIMETYPE:
                        return True
        except (zipfile.BadZipFile, KeyError, RuntimeError):
            return False
    return False


def _ledger_sha256(receipts: list[dict[str, Any]]) -> str:
    return hashlib.sha256(
        json.dumps(receipts, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _restore_auditum(
    bundle: Path,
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

    if not hasattr(AkousmataStore, "put_auditum"):
        raise RuntimeError(
            "Restoring .auditum archives requires akousma>=0.12.0 with auditum>=0.1.0 support "
            "(installed AkousmataStore does not support put_auditum)"
        )

    try:
        from akousma.auditum_bridge import auditum_summary_for_index
    except ImportError as exc:
        raise RuntimeError(
            "Restoring .auditum archives requires akousma.auditum_bridge (akousma>=0.12.0)"
        ) from exc

    import_auditum_fn = None
    try:
        from akousmata_app.auditum_io import import_auditum as _akousmata_import_auditum

        import_auditum_fn = _akousmata_import_auditum
    except ImportError:
        import_auditum_fn = None

    with AkousmataStore(current_store) as store:
        before = store.forgetting_receipts()
        before_receipt_ids = {r["receipt_id"] for r in before}
        before_forgotten_ids = {r["akousma_id"] for r in before}

        registry = (
            store._auditum_tombstone_registry()
            if hasattr(store, "_auditum_tombstone_registry")
            else None
        )
        preview = auditum_summary_for_index(
            payload,
            verify_signatures=verify_signatures,
            registry=registry,
        )
        genesis_id = preview["genesis_id"]
        akousma_id = preview.get("akousma_id")

        # Monotonic forgetting non-resurrection check against the current ledger
        if genesis_id in before_forgotten_ids:
            raise ValueError(
                f"Current forgetting ledger refuses resurrection of {genesis_id!r}"
            )
        if akousma_id and akousma_id in before_forgotten_ids:
            raise ValueError(
                f"Current forgetting ledger refuses resurrection of akousma {akousma_id!r}"
            )
        for lid in preview.get("logical_ids") or []:
            if isinstance(lid, str) and lid.startswith("urn:sfl:akousma:"):
                aid = lid.removeprefix("urn:sfl:akousma:")
                if aid in before_forgotten_ids:
                    raise ValueError(
                        f"Current forgetting ledger refuses resurrection of logical_id {lid!r}"
                    )

        already_present = store.get_auditum(genesis_id) is not None

        if import_auditum_fn is not None:
            receipt = import_auditum_fn(
                store,
                payload,
                verify_signatures=verify_signatures,
                import_akousma=True,
            )
        else:
            stored = store.put_auditum(
                payload,
                verify_signatures=verify_signatures,
                import_akousma=True,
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

        after = store.forgetting_receipts()
        if not before_receipt_ids <= {r["receipt_id"] for r in after}:
            raise RuntimeError("Current forgetting ledger changed unexpectedly")

    return dict(
        contract="listening-stack/memory-restore/v1",
        source_format="auditum/1",
        genesis_id=genesis_id,
        akousma_id=akousma_id,
        is_sfl_akousma=bool(preview.get("is_sfl_akousma")),
        outcome="reused" if already_present else "imported",
        import_receipt=receipt,
        current_ledger_preserved=True,
        current_ledger_sha256=_ledger_sha256(after),
        database_replaced=False,
        runtime_rollback="Use the prior pinned runtime; records and current revocations are not rolled back",
    )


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

    size = bundle.stat().st_size
    if size > MAX_AUDITUM_BUNDLE_BYTES:
        raise ValueError("Restore archive exceeds 64 MiB")
    payload = bundle.read_bytes()

    if is_auditum_archive(bundle, payload):
        return _restore_auditum(
            bundle,
            payload,
            current_store,
            verify_signatures=verify_signatures,
        )

    if size > MAX_LEGACY_BUNDLE_BYTES:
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
    return dict(
        contract="listening-stack/memory-restore/v1",
        import_receipt=receipt,
        current_ledger_preserved=True,
        current_ledger_sha256=_ledger_sha256(after),
        database_replaced=False,
        runtime_rollback="Use the prior pinned runtime; records and current revocations are not rolled back",
    )
