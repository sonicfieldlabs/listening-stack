import hashlib
import io
import math
import struct
import sys
import wave
import zipfile
from pathlib import Path

import pytest

from listening_stack.memory_restore import AUDITUM_MIMETYPE, is_auditum_archive, restore

AUDITUM_VECTORS_DIR = Path(__file__).resolve().parents[2] / "auditum-record" / "conformance" / "vectors"


def _make_wav_bytes(sample_rate: int = 8000, samples: int = 80, freq: float = 440.0) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(samples):
            frames.extend(struct.pack("<h", int(8000 * math.sin(2.0 * math.pi * freq * i / sample_rate))))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def test_restore_refuses_missing_current_ledger(tmp_path):
    with pytest.raises(ValueError, match="initialized"):
        restore(tmp_path/"archive.zip", tmp_path/"missing")


def test_is_auditum_archive_detection(tmp_path):
    # Extension detection
    assert is_auditum_archive(tmp_path / "encounter.auditum", b"not-zip")

    # Content detection via OCF-ZIP mimetype entry even when renamed .zip
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("mimetype", AUDITUM_MIMETYPE)
    assert is_auditum_archive(tmp_path / "renamed.zip", buf.getvalue())

    # Ordinary legacy bundle zip is NOT detected as .auditum
    legacy_buf = io.BytesIO()
    with zipfile.ZipFile(legacy_buf, "w") as zf:
        zf.writestr("manifest.json", b"{}")
    assert not is_auditum_archive(tmp_path / "legacy.zip", legacy_buf.getvalue())


def test_auditum_restore_explicit_error_on_legacy_store(tmp_path, monkeypatch):
    store_dir = tmp_path / "current"
    store_dir.mkdir()
    (store_dir / "index.sqlite").write_bytes(b"")
    archive = tmp_path / "sample.auditum"
    archive.write_bytes(b"PK\x03\x04placeholder")

    class LegacyStore:
        def __init__(self, root):
            self.root = root

    fake_akousma = type(sys)("akousma")
    fake_akousma.AkousmataStore = LegacyStore
    monkeypatch.setitem(sys.modules, "akousma", fake_akousma)

    with pytest.raises(RuntimeError, match="akousma>=0.12.0"):
        restore(archive, store_dir)


def test_legacy_zip_refuses_auditum_only_restore_flags(tmp_path):
    store_dir = tmp_path / "current"
    store_dir.mkdir()
    (store_dir / "index.sqlite").write_bytes(b"")
    legacy = tmp_path / "legacy.zip"
    with zipfile.ZipFile(legacy, "w") as zf:
        zf.writestr("manifest.json", b"{}")

    with pytest.raises(ValueError, match="archive_only"):
        restore(legacy, store_dir, archive_only=True)
    with pytest.raises(ValueError, match="verify_signatures"):
        restore(legacy, store_dir, verify_signatures=True)


@pytest.mark.parametrize("version", ["1.7.0", "1.8.0"])
def test_bundle_upgrade_retry_and_current_revocation(tmp_path, monkeypatch, version):
    akousma = pytest.importorskip("akousma")
    bundles = pytest.importorskip("akousmata_app.bundles")
    source_root = tmp_path / "source"
    target_root = tmp_path / "current"
    monkeypatch.setenv("AKOUSMATA_PATH",str(source_root))
    with akousma.AkousmataStore(source_root) as source, akousma.AkousmataStore(target_root) as target:
        record=akousma.new_akousma(audio={"asset_id":"synthetic", "uri":"file:///unavailable/synthetic.wav"},originating_app="restore-fixture")
        record["schema_version"] = version
        record["provenance"]["consent_status"]="owned"
        source.put(record, supported_versions=[version])
        result=bundles.export_bundle(source,[record["akousma_id"]])
    archive=Path(result["archive"])
    with pytest.raises(ValueError):
        restore(archive, target_root, supported_contracts=[])
    assert restore(archive,target_root)["current_ledger_preserved"]
    with akousma.AkousmataStore(target_root) as target:
        assert target.get(record["akousma_id"])["schema_version"] == version
    assert restore(archive,target_root)["import_receipt"]["records"][0]["outcome"]=="reused"
    with akousma.AkousmataStore(target_root) as target:
        target.forget(record["akousma_id"])
    with pytest.raises(ValueError,match="forgetting"):
        restore(archive,target_root)
    with akousma.AkousmataStore(target_root) as target:
        assert target.get(record["akousma_id"]) is None
        assert target.forgotten(record["akousma_id"])


def test_auditum_sfl_restore_retry_and_monotonic_forgetting(tmp_path):
    akousma = pytest.importorskip("akousma")
    if not hasattr(akousma.AkousmataStore, "put_auditum"):
        pytest.skip("Installed akousma wheel predates 0.12.0 .auditum support")

    source_root = tmp_path / "source"
    target_root = tmp_path / "current"
    wav = _make_wav_bytes()
    wav_sha = hashlib.sha256(wav).hexdigest()

    with akousma.AkousmataStore(source_root) as source, akousma.AkousmataStore(target_root) as target:
        # Existing local record + pre-existing forgetting receipt in target store
        existing = akousma.new_akousma(audio={"asset_id": "local_keep"}, originating_app="oida", summary="Local kept")
        target.put(existing)
        prior_gone = akousma.new_akousma(audio={"asset_id": "prior_gone"}, originating_app="oida", summary="Already forgotten")
        target.put(prior_gone)
        target.forget_with_receipt(prior_gone["akousma_id"], actor="owner", reason="prior forget")
        prior_ledger_ids = {r["receipt_id"] for r in target.forgetting_receipts()}

        # Build SFL .auditum from source store
        uri = source.put_audio(wav, ext="wav")
        rec = akousma.new_akousma(
            audio={"asset_id": "sfl_audio_1", "uri": uri, "content_hash": f"sha256:{wav_sha}", "duration_seconds": 0.01},
            originating_app="oida",
            summary="Restorable SFL encounter",
        )
        source.put(rec)
        source.append_overlay(rec["akousma_id"], kind="summary_rename", payload={"summary": "Updated view"})
        archive = tmp_path / "sfl.auditum"
        source.export_record_as_auditum(rec["akousma_id"], output_path=archive)

    # A local snapshot grant must be made by the receiving host for these exact bytes.
    with pytest.raises(PermissionError, match="host-approved"):
        restore(archive, target_root)
    with akousma.AkousmataStore(target_root) as target:
        assert not target.list_auditums() and target.get(rec["akousma_id"]) is None
        target.approve_auditum_media(
            hashlib.sha256(archive.read_bytes()).hexdigest(), audience="owner_local", local_snapshot=True,
        )

    # 1. Restore into target store (preserving existing record + forgetting ledger)
    res1 = restore(archive, target_root)
    assert res1["contract"] == "listening-stack/memory-restore/v1"
    assert res1["source_format"] == "auditum/1"
    assert res1["current_ledger_preserved"] is True
    assert res1["database_replaced"] is False
    assert res1["is_sfl_akousma"] is True
    assert res1["akousma_id"] == rec["akousma_id"]
    assert res1["outcome"] == "imported"

    with akousma.AkousmataStore(target_root) as target:
        assert target.get(existing["akousma_id"]) is not None
        assert target.get(rec["akousma_id"])["summary"] == "Restorable SFL encounter"
        assert target.effective_record(rec["akousma_id"])["summary"] == "Updated view"
        assert target.get_auditum(res1["genesis_id"]) is not None
        assert prior_ledger_ids <= {r["receipt_id"] for r in target.forgetting_receipts()}

    # 2. Retry idempotency
    res2 = restore(archive, target_root)
    assert res2["outcome"] == "reused"
    assert res2["current_ledger_sha256"] == res1["current_ledger_sha256"]

    # 3. Monotonic forgetting refusal after forgetting the restored akousma_id
    with akousma.AkousmataStore(target_root) as target:
        target.forget_with_receipt(rec["akousma_id"], actor="owner", reason="consent withdrawn")
    with pytest.raises(ValueError, match="forgotten|forgetting"):
        restore(archive, target_root)
    with akousma.AkousmataStore(target_root) as target:
        assert target.get(rec["akousma_id"]) is None
        assert target.forgotten(rec["akousma_id"]) is not None


def test_auditum_external_tier0_restore_retry_and_genesis_forgetting(tmp_path):
    akousma = pytest.importorskip("akousma")
    auditum = pytest.importorskip("auditum")
    if not hasattr(akousma.AkousmataStore, "put_auditum"):
        pytest.skip("Installed akousma wheel predates 0.12.0 .auditum support")

    target_root = tmp_path / "current"
    with akousma.AkousmataStore(target_root):
        pass

    # Use real external Tier 0 conformance fixtures when available, else synthesize a pure Tier 0 archive
    candidates = []
    if AUDITUM_VECTORS_DIR.is_dir():
        for name in (
            "pos-01-minimal-tier0-bare.auditum",
            "pos-02-bioacoustics-audiomoth-birdnet-redacted.auditum",
        ):
            p = AUDITUM_VECTORS_DIR / name
            if p.is_file():
                candidates.append(p)
    if not candidates:
        tier0_dir = tmp_path / "tier0.auditum.d"
        auditum.init_bundle(
            tier0_dir,
            subject="Synthetic external Tier 0 encounter",
            created_at="2026-12-28T00:00:00Z",
            projection="absent",
            profiles=[],
            include_markdown=False,
        )
        tier0_file = tmp_path / "tier0.auditum"
        auditum.pack(tier0_dir, tier0_file)
        candidates.append(tier0_file)

    for archive in candidates:
        res1 = restore(archive, target_root)
        assert res1["contract"] == "listening-stack/memory-restore/v1"
        assert res1["source_format"] == "auditum/1"
        assert res1["is_sfl_akousma"] is False
        assert res1["akousma_id"] is None
        assert res1["outcome"] == "imported"
        assert res1["current_ledger_preserved"] is True
        assert res1["database_replaced"] is False

        # Retry is idempotent
        res2 = restore(archive, target_root)
        assert res2["outcome"] == "reused"
        assert res2["genesis_id"] == res1["genesis_id"]

        # Forgetting the external genesis_id refuses resurrection
        with akousma.AkousmataStore(target_root) as target:
            assert target.forget_auditum(res1["genesis_id"], actor="steward", reason="purge") is not None
        with pytest.raises(ValueError, match="forgotten|forgetting"):
            restore(archive, target_root)
        with akousma.AkousmataStore(target_root) as target:
            assert target.get_auditum(res1["genesis_id"]) is None
            assert target.forgotten(res1["genesis_id"]) is not None


def test_auditum_restore_fallback_without_akousmata_app_auditum_io(tmp_path, monkeypatch):
    akousma = pytest.importorskip("akousma")
    auditum = pytest.importorskip("auditum")
    if not hasattr(akousma.AkousmataStore, "put_auditum"):
        pytest.skip("Installed akousma wheel predates 0.12.0 .auditum support")

    monkeypatch.setitem(sys.modules, "akousmata_app.auditum_io", None)

    target_root = tmp_path / "current"
    with akousma.AkousmataStore(target_root):
        pass

    tier0_dir = tmp_path / "fallback.auditum.d"
    auditum.init_bundle(
        tier0_dir,
        subject="Fallback direct store.put_auditum encounter",
        created_at="2026-12-28T00:00:00Z",
        projection="absent",
        profiles=[],
        include_markdown=False,
    )
    archive = tmp_path / "fallback.auditum"
    auditum.pack(tier0_dir, archive)

    res = restore(archive, target_root)
    assert res["source_format"] == "auditum/1"
    assert res["outcome"] == "imported"
    assert res["import_receipt"]["contract"] == "akousma/auditum-store-import/v1"
    assert res["current_ledger_preserved"] is True


def test_detection_never_reads_central_directory(tmp_path, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("mimetype", AUDITUM_MIMETYPE)
    header = buf.getvalue()[:65]
    monkeypatch.setattr(zipfile, "ZipFile", lambda *a, **k: pytest.fail("unexpected ZIP parsing"))
    path = tmp_path / "renamed.zip"
    assert is_auditum_archive(path, header)
    assert not is_auditum_archive(path, header[:64])
    for offset in (8, 18, 22, 26, 28, 30, 38):
        changed = bytearray(header)
        changed[offset] ^= 1
        assert not is_auditum_archive(path, bytes(changed))


@pytest.fixture(params=["navigator", "direct"])
def archive_store(request, tmp_path, monkeypatch):
    akousma = pytest.importorskip("akousma")
    if not hasattr(akousma.AkousmataStore, "verified_auditum"):
        pytest.skip("Transactional Auditum support required")
    if request.param == "direct":
        monkeypatch.setitem(sys.modules, "akousmata_app.auditum_io", None)
    else:
        pytest.importorskip("akousmata_app.auditum_io")
    root = tmp_path / "current"
    with akousma.AkousmataStore(root):
        pass
    return root


@pytest.mark.parametrize("version", ["1.8.0", "1.9.0"])
def test_admission_failure_rolls_back_everything(tmp_path, archive_store, version):
    import akousma
    from akousma.auditum_bridge import akousma_to_auditum

    rec = akousma.new_akousma(audio={"asset_id": "unadapted"}, originating_app="oida")
    rec["schema_version"] = version
    path = tmp_path / "unadapted.auditum"
    path.write_bytes(akousma_to_auditum(rec))
    with pytest.raises(ValueError, match="adapter"):
        restore(path, archive_store)
    with akousma.AkousmataStore(archive_store) as store:
        assert store.get(rec["akousma_id"]) is None
        assert not store.list_auditums() and not store.change_sequence()
        assert not list(store.auditum_dir.rglob("*.auditum"))


def test_identity_conflict_and_overlay_restore(tmp_path, archive_store):
    import akousma

    path = tmp_path / "renamed.zip"
    with akousma.AkousmataStore(tmp_path / "source") as source:
        rec = akousma.new_akousma(audio={"asset_id": "source"}, originating_app="oida", summary="base")
        rid = source.put(rec)
        source.append_overlay(rid, kind="summary_rename", payload={"summary": "effective"})
        path.write_bytes(source.export_record_as_auditum(rid))
        overlays = source.list_overlays(rid)
    assert restore(path, archive_store)["outcome"] == "imported"
    assert restore(path, archive_store)["outcome"] == "reused"
    with akousma.AkousmataStore(archive_store) as store:
        assert store.get(rid)["summary"] == "base"
        assert store.effective_record(rid)["summary"] == "effective"
        assert store.list_overlays(rid) == overlays
    from akousma.auditum_bridge import akousma_to_auditum

    path.write_bytes(akousma_to_auditum(dict(rec, summary="different")))
    with pytest.raises(ValueError, match="identity conflict"):
        restore(path, archive_store)
    with akousma.AkousmataStore(archive_store) as store:
        assert len(store.list_auditums()) == 1
        assert store.get(rid)["summary"] == "base" and store.list_overlays(rid) == overlays


def test_post_import_failure_rolls_back_staged_objects(tmp_path, archive_store, monkeypatch):
    import akousma
    from akousma.auditum_bridge import akousma_to_auditum

    record = akousma.new_akousma(audio={"asset_id": "one"}, originating_app="oida")
    path = tmp_path / "one.auditum"
    path.write_bytes(akousma_to_auditum(record))
    original = akousma.AkousmataStore.forgetting_receipts

    def fail_after_admission(store):
        assert store.conn.in_transaction
        if store.get(record["akousma_id"]):
            raise RuntimeError("ledger read failed")
        return original(store)

    monkeypatch.setattr(akousma.AkousmataStore, "forgetting_receipts", fail_after_admission)
    with pytest.raises(RuntimeError, match="ledger read failed"):
        restore(path, archive_store)
    with akousma.AkousmataStore(archive_store) as store:
        assert not store.get(record["akousma_id"]) and not store.list_auditums()
        assert not store.change_sequence() and not list(store.auditum_dir.rglob("*.auditum"))


def test_secondary_logical_id_and_invalid_archive_refused(tmp_path, archive_store):
    import akousma
    import auditum

    path = tmp_path / "external.auditum"
    path.write_bytes(b"not a zip")
    with pytest.raises(ValueError):
        restore(path, archive_store)
    with akousma.AkousmataStore(archive_store) as store:
        rid = store.put(akousma.new_akousma(audio={"asset_id": "alias"}, originating_app="oida"))
        store.forget(rid)
    directory = tmp_path / "external"
    auditum.init_bundle(directory, subject="linked", logical_ids=["urn:sfl:akousma:other", "urn:sfl:akousma:" + rid])
    auditum.pack(directory, path, overwrite=True)
    with pytest.raises(ValueError, match="forgotten|forgetting"):
        restore(path, archive_store)
    with akousma.AkousmataStore(archive_store) as store:
        assert store.forgotten(rid) and not store.list_auditums()


def test_approved_cut_survives_successor_and_rejects_earlier_snapshot(tmp_path, archive_store):
    import akousma
    import auditum

    directory = tmp_path / "encounter"
    _, _, gid = auditum.init_bundle(directory, subject="memory", created_at="2025-01-01T00:00:00Z")
    observation = {
        "kind": "observation", "listener": {"type": "human", "id": "observer"},
        "time_basis": "unanchored", "tiers": [],
    }
    layer, _ = auditum.append_layer(directory, observation, created_at="2025-01-01T00:01:00Z")
    stale = tmp_path / "old.auditum"
    auditum.pack(directory, stale)
    tombstone, _ = auditum.forget_items(
        directory, pruned_layer_ids=[layer], authority="owner", reason="withdrawn",
        created_at="2025-01-01T00:02:00Z",
    )
    cut = tmp_path / "cut.auditum"
    auditum.pack(directory, cut)
    with akousma.AkousmataStore(archive_store) as store:
        store.put_auditum(cut, approved_pruning=[(gid, tombstone, "encounter")])
    assert restore(cut, archive_store)["outcome"] == "reused"
    auditum.append_layer(directory, observation, created_at="2025-01-01T00:03:00Z")
    successor = tmp_path / "successor.auditum"
    auditum.pack(directory, successor)
    assert restore(successor, archive_store)["outcome"] == "updated"
    with pytest.raises(ValueError):
        restore(stale, archive_store)
    with akousma.AkousmataStore(archive_store) as store:
        assert layer in store._auditum_tombstone_registry()[gid]["pruned_layer_ids"]
        assert store.read_auditum_bytes(gid) == successor.read_bytes()


@pytest.mark.skipif(not AUDITUM_VECTORS_DIR.is_dir(), reason="Conformance vectors unavailable")
def test_changed_snapshot_cannot_reverse_revocation(archive_store):
    import akousma

    grant, revoked = [next(AUDITUM_VECTORS_DIR.glob(f"pos-{key}-*")) for key in ("13", "14")]
    first = restore(grant, archive_store)
    second = restore(revoked, archive_store)
    assert first["genesis_id"] == second["genesis_id"]
    assert first["outcome"] == "imported" and second["outcome"] == "updated"
    assert restore(revoked, archive_store)["outcome"] == "reused"
    with pytest.raises(ValueError, match="Stale"):
        restore(grant, archive_store)
    with akousma.AkousmataStore(archive_store) as store:
        assert store.read_auditum_bytes(first["genesis_id"]) == revoked.read_bytes()


@pytest.mark.parametrize("projection", ["full", "redacted"])
def test_second_restore_keeps_overlays_after_locator_quarantine(tmp_path, archive_store, projection):
    import akousma
    import auditum

    first_archive = tmp_path / "first.auditum"
    second_archive = tmp_path / "second.auditum"
    with akousma.AkousmataStore(tmp_path / "source") as source:
        rid = source.put(akousma.new_akousma(
            audio={"asset_id": "capture", "uri": "file:///source-only.wav"},
            originating_app="oida", summary="original",
        ))
        first = source.append_overlay(rid, kind="summary_rename", payload={"summary": "first view"})
        first_archive.write_bytes(source.export_record_as_auditum(rid, include_audio=False))
    initial = restore(first_archive, archive_store)
    assert initial["outcome"] == "imported"
    with akousma.AkousmataStore(archive_store) as middle:
        quarantined = middle.get(rid)
        assert "uri" not in quarantined["audio"]
        assert middle.record_sha256(rid) != first["target_record_sha256"]
        assert middle.list_overlays(rid) == [first]
        assert middle.effective_record(rid)["summary"] == "first view"
        amended = middle.append_overlay(rid, kind="summary_rename", payload={"summary": "second view"})
        assert amended["parent_overlay_ids"] == [first["overlay_id"]]
        second_archive.write_bytes(middle.export_record_as_auditum(
            rid, include_audio=False, target_projection=projection,
        ))

    archive = auditum.load_container(second_archive)
    assert archive.manifest["projection"] == projection
    if projection == "redacted":
        assert not any(path.startswith("disclosures/") for path in archive.payloads)
        assert b"source-only.wav" not in archive.manifest_raw + b"".join(archive.payloads.values())
    destination = tmp_path / "destination"
    with akousma.AkousmataStore(destination):
        pass
    second = restore(second_archive, destination)
    assert second["outcome"] == "imported"
    assert second["import_receipt"]["contract"] == initial["import_receipt"]["contract"]
    assert restore(second_archive, destination)["outcome"] == "reused"
    with akousma.AkousmataStore(destination) as final:
        assert final.get(rid) == quarantined
        assert akousma.topological_overlays(final.list_overlays(rid)) == [first, amended]
        assert final.effective_record(rid)["summary"] == "second view"


def test_auditum_draft2_embeddings_and_subclip_relations_round_trip(tmp_path, archive_store):
    import json

    import akousma
    import auditum

    if not hasattr(auditum, "extract_embeddings"):
        pytest.skip("Auditum v1.0-draft2 (auditum>=0.2.0) required")

    space = {
        "model": "clap-laion-htsat",
        "revision": "a" * 40,
        "preprocessing_sha256": "d" * 64,
        "dimensions": 4,
        "pooling": "mean",
        "metric": "cosine",
    }
    vec = [0.5, 0.5, 0.5, 0.5]
    archive = tmp_path / "draft2.auditum"
    with akousma.AkousmataStore(tmp_path / "source") as source:
        peer_id = source.put(akousma.new_akousma(audio={"asset_id": "peer"}, originating_app="oida"))
        rec = akousma.new_akousma(
            audio={"asset_id": "draft2_clip", "duration_seconds": 3.5},
            originating_app="oida",
            summary="draft2 encounter",
            listening={
                "oida.moss": {
                    "created_at": "2026-12-28T00:00:00Z",
                    "payload": {
                        "caption": "resonant bell",
                        "listening_mode": "focused",
                        "apparatus": {"provider_id": "local", "model_id": "moss-v1"},
                        "telemetry": {"status": "complete", "latency_ms": 18.0},
                    },
                }
            },
            extensions={"akousmata.app": {"embedding": {"space": space, "vector": vec}}},
        )
        rid = source.put(rec)
        rel = akousma.relation("compares_with", peer_id, "matched attack window")
        rel["source_time_range_ms"] = [200.0, 1400.0]
        rel["target_time_range_ms"] = [0.0, 1200.0]
        source.append_overlay(rid, kind="relation", payload={"relation": rel}, actor="algophony")
        expected_overlays = source.list_overlays(rid)
        source.export_record_as_auditum(rid, output_path=archive)

    assert auditum.verify(archive).ok
    source_embs = auditum.extract_embeddings(archive)
    assert len(source_embs) == 1 and source_embs[0].space == space and list(source_embs[0].vector) == vec

    res1 = restore(archive, archive_store)
    assert res1["outcome"] == "imported"
    assert res1["source_format"] == "auditum/1"
    assert res1["is_sfl_akousma"] is True
    assert restore(archive, archive_store)["outcome"] == "reused"

    with akousma.AkousmataStore(archive_store) as target:
        assert target.list_overlays(rid) == expected_overlays
        effective_rels = target.effective_record(rid)["lineage"]["relations"]
        assert effective_rels[0]["source_time_range_ms"] == [200.0, 1400.0]
        assert effective_rels[0]["target_time_range_ms"] == [0.0, 1200.0]
        restored_copy = tmp_path / "restored-copy.auditum"
        restored_copy.write_bytes(target.read_auditum_bytes(res1["genesis_id"]))
        restored_embs = auditum.extract_embeddings(restored_copy)
        assert len(restored_embs) == 1
        assert restored_embs[0].space == space and list(restored_embs[0].vector) == vec
        container = auditum.load_container(restored_copy)
        rel_layers = [
            json.loads(container.payloads[p])
            for p, e in container.manifest["entries"].items()
            if e["role"] == "layer" and json.loads(container.payloads[p]).get("annotation_type") == "relation"
        ]
        assert rel_layers[0]["relations"][0]["source_time_range_ms"] == [200.0, 1400.0]
        assert rel_layers[0]["relations"][0]["target_time_range_ms"] == [0.0, 1200.0]
        target.forget_with_receipt(rid, actor="owner", reason="withdrawn")

    with pytest.raises(ValueError, match="forgotten|forgetting"):
        restore(archive, archive_store)


def test_redacted_sfl_auditum_with_stripped_disclosures_restores_archive_only(tmp_path, archive_store):
    import akousma
    import auditum

    redacted_archive = tmp_path / "redacted-with-location.auditum"
    with akousma.AkousmataStore(tmp_path / "source") as source:
        wav = _make_wav_bytes()
        uri = source.put_audio(wav, ext="wav")
        rec = akousma.new_akousma(
            audio={
                "asset_id": "loc_audio_1",
                "uri": uri,
                "content_hash": "sha256:" + hashlib.sha256(wav).hexdigest(),
                "duration_seconds": 0.01,
            },
            originating_app="oida",
            summary="redacted field recording",
            location={"lat": 6.2442, "lon": -75.5812, "label": "private-valley", "source": "gps"},
        )
        rec["provenance"]["consent_status"] = "owned"
        rid = source.put(rec)
        source.export_record_as_auditum(
            rid,
            output_path=redacted_archive,
            target_projection="redacted",
            include_audio=False,
        )

    container = auditum.load_container(redacted_archive)
    assert container.manifest["projection"] == "redacted"
    assert not any(p.startswith("disclosures/") for p in container.payloads)
    assert b"private-valley" not in container.manifest_raw + b"".join(container.payloads.values())

    # Restores gracefully in archive-only mode instead of crashing on legacy digest mismatch.
    res1 = restore(redacted_archive, archive_store)
    assert res1["contract"] == "listening-stack/memory-restore/v1"
    assert res1["source_format"] == "auditum/1"
    assert res1["is_sfl_akousma"] is True
    assert res1["akousma_id"] == rid
    assert res1["projection"] == "redacted"
    assert res1["archive_only"] is True
    assert res1["outcome"] == "imported"
    assert res1["current_ledger_preserved"] is True
    assert res1["database_replaced"] is False

    with akousma.AkousmataStore(archive_store) as target:
        assert target.get_auditum(res1["genesis_id"]) is not None
        assert target.get(rid) is None

    # Retry is idempotent and preserves archive_only metadata.
    res2 = restore(redacted_archive, archive_store)
    assert res2["outcome"] == "reused"
    assert res2["projection"] == "redacted"
    assert res2["archive_only"] is True
    assert res2["current_ledger_sha256"] == res1["current_ledger_sha256"]

    # Monotonic forgetting non-resurrection is still enforced.
    with akousma.AkousmataStore(archive_store) as target:
        assert target.forget_auditum(res1["genesis_id"], actor="owner", reason="withdrawn") is not None
    with pytest.raises(ValueError, match="forgotten|forgetting"):
        restore(redacted_archive, archive_store)
    with akousma.AkousmataStore(archive_store) as target:
        assert target.get_auditum(res1["genesis_id"]) is None
        assert target.forgotten(res1["genesis_id"]) is not None


def test_explicit_archive_only_flag_on_full_sfl_auditum_and_forgetting(tmp_path, archive_store):
    import akousma

    full_archive = tmp_path / "full-sfl.auditum"
    with akousma.AkousmataStore(tmp_path / "source") as source:
        rec = akousma.new_akousma(
            audio={"asset_id": "full_only_1", "duration_seconds": 1.5},
            originating_app="oida",
            summary="full sfl record",
        )
        rid = source.put(rec)
        source.export_record_as_auditum(rid, output_path=full_archive, include_audio=False)

    res1 = restore(full_archive, archive_store, archive_only=True)
    assert res1["source_format"] == "auditum/1"
    assert res1["is_sfl_akousma"] is True
    assert res1["akousma_id"] == rid
    assert res1["projection"] == "full"
    assert res1["archive_only"] is True
    assert res1["outcome"] == "imported"

    with akousma.AkousmataStore(archive_store) as target:
        assert target.get_auditum(res1["genesis_id"]) is not None
        assert target.get(rid) is None
        # Forgetting the akousma_id refuses resurrection even with archive_only=True.
        target.forget_with_receipt(rid, actor="owner", reason="never resurrect")

    with pytest.raises(ValueError, match="forgotten|forgetting"):
        restore(full_archive, archive_store, archive_only=True)


def test_tampered_full_and_forged_redacted_archives_fail_closed(tmp_path, archive_store):
    import json

    import akousma
    import auditum

    rec = akousma.new_akousma(
        audio={"asset_id": "tamper_1", "duration_seconds": 1.0},
        originating_app="oida",
        summary="integrity check",
    )
    with akousma.AkousmataStore(tmp_path / "source") as source:
        rid = source.put(rec)
        full_path = tmp_path / "full-valid.auditum"
        source.export_record_as_auditum(rid, output_path=full_path, include_audio=False)

    # 1. Corrupting a byte in a full archive fails closed.
    raw = bytearray(full_path.read_bytes())
    raw[-10] ^= 0xFF
    corrupted = tmp_path / "full-corrupted.auditum"
    corrupted.write_bytes(bytes(raw))
    with pytest.raises(ValueError):
        restore(corrupted, archive_store)

    # 2. Forging legacy_source_sha256 inside an otherwise structurally valid full
    #    OR disclosure-free redacted archive fails closed (both default and archive_only).
    for proj in ("full", "redacted"):
        unpacked = tmp_path / f"forged-{proj}.auditum.d"
        auditum.unpack(full_path, unpacked)
        manifest_path = unpacked / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        gid = manifest["genesis_id"]
        old_layer_path = unpacked / "layers" / "sha256" / f"{gid.removeprefix('sha256:')}.json"
        layer = json.loads(old_layer_path.read_text(encoding="utf-8"))
        layer["ext"]["org.sonicfieldlabs.akousma/1"]["legacy_source_sha256"] = "0" * 64
        forged_dir = tmp_path / f"rebuilt-{proj}.auditum.d"
        auditum.init_bundle(
            forged_dir,
            subject=layer["subject"],
            created_at=layer["created_at"],
            projection="full",
            profiles=manifest["profiles"],
            logical_ids=manifest["logical_ids"],
            media_entries=manifest["media"],
            ext=layer["ext"],
            include_markdown=False,
        )
        pack_dir = forged_dir
        if proj == "redacted":
            pack_dir = tmp_path / "rebuilt-redacted-projected.auditum.d"
            auditum.project(
                forged_dir,
                pack_dir,
                target_projection="redacted",
                authority="test",
                context={
                    "destination_audience": "public",
                    "evaluation_time": layer["created_at"],
                    "public_fields_reviewed": True,
                    "reviewed_profiles": ["org.sonicfieldlabs.akousma/1"],
                },
                created_at=layer["created_at"],
                include_markdown=False,
            )
        forged_path = tmp_path / f"forged-{proj}.auditum"
        auditum.pack(pack_dir, forged_path)
        with pytest.raises(ValueError, match="Legacy digest mismatch"):
            restore(forged_path, archive_store)
        with pytest.raises(ValueError, match="Legacy digest mismatch"):
            restore(forged_path, archive_store, archive_only=True)

    # 3. Verified redacted archive carrying an unmatched profile disclosure_binding
    #    with an empty projection_receipt and incorrect legacy_source_sha256 MUST fail closed.
    unpacked_ub = tmp_path / "unmatched-binding-src.auditum.d"
    auditum.unpack(full_path, unpacked_ub)
    ub_manifest = json.loads((unpacked_ub / "manifest.json").read_text(encoding="utf-8"))
    ub_gid = ub_manifest["genesis_id"]
    ub_layer = json.loads(
        (unpacked_ub / "layers" / "sha256" / f"{ub_gid.removeprefix('sha256:')}.json").read_text(encoding="utf-8")
    )
    ub_ext = ub_layer["ext"]
    ub_ext["org.sonicfieldlabs.akousma/1"]["legacy_source_sha256"] = "0" * 64
    ub_ext["org.sonicfieldlabs.akousma/1"]["disclosure_bindings"] = [
        {
            "disclosure_id": "sha256:" + "a" * 64,
            "category": "location",
            "audience": "owner_local",
            "target_field": "location",
        }
    ]
    ub_dir = tmp_path / "unmatched-binding.auditum.d"
    auditum.init_bundle(
        ub_dir,
        subject=ub_layer["subject"],
        created_at=ub_layer["created_at"],
        projection="full",
        profiles=ub_manifest["profiles"],
        logical_ids=ub_manifest["logical_ids"],
        media_entries=ub_manifest["media"],
        ext=ub_ext,
        include_markdown=False,
    )
    ub_proj_dir = tmp_path / "unmatched-binding-redacted.auditum.d"
    auditum.project(
        ub_dir,
        ub_proj_dir,
        target_projection="redacted",
        authority="test",
        context={
            "destination_audience": "public",
            "evaluation_time": ub_layer["created_at"],
            "public_fields_reviewed": True,
            "reviewed_profiles": ["org.sonicfieldlabs.akousma/1"],
        },
        created_at=ub_layer["created_at"],
        include_markdown=False,
    )
    ub_path = tmp_path / "unmatched-binding-redacted.auditum"
    auditum.pack(ub_proj_dir, ub_path)
    assert auditum.verify(ub_path).ok
    from akousma.auditum_bridge import auditum_summary_for_index

    assert auditum_summary_for_index(ub_path)["is_sfl_akousma"] is True
    ub_container = auditum.load_container(ub_path)
    ub_receipts = [
        json.loads(raw.decode("utf-8"))
        for p, raw in ub_container.payloads.items()
        if p.startswith("layers/sha256/") and json.loads(raw.decode("utf-8")).get("subtype") == "projection_receipt"
    ]
    assert ub_receipts and ub_receipts[0]["stripped_disclosure_ids"] == []
    assert not ub_receipts[0].get("stripped_feature_sha256")
    with pytest.raises(ValueError, match="Legacy digest mismatch"):
        restore(ub_path, archive_store)
    with pytest.raises(ValueError, match="Legacy digest mismatch"):
        restore(ub_path, archive_store, archive_only=True)

    with akousma.AkousmataStore(archive_store) as target:
        assert not target.list_auditums()
        assert target.get(rid) is None


def test_verify_signatures_flag_verifies_valid_and_rejects_tampered(tmp_path, archive_store):
    import json

    import auditum

    priv, _pub = auditum.generate_ed25519_keypair()
    bundle_dir = tmp_path / "signed.auditum.d"
    auditum.init_bundle(
        bundle_dir,
        subject="signed external encounter",
        created_at="2026-12-28T00:00:00Z",
        projection="absent",
        profiles=[],
        include_markdown=False,
    )
    auditum.append_layer(
        bundle_dir,
        {
            "kind": "observation",
            "listener": {"type": "human", "id": "observer"},
            "time_basis": "unanchored",
            "tiers": [],
        },
        created_at="2026-12-28T00:01:00Z",
        signing_private_key=priv,
        signer_label="steward",
    )
    signed_path = tmp_path / "signed.auditum"
    auditum.pack(bundle_dir, signed_path, verify_signatures=True)

    res = restore(signed_path, archive_store, verify_signatures=True)
    assert res["outcome"] == "imported"
    assert res["projection"] == "absent"
    assert res["import_receipt"]["signatures_verified"]

    # Tamper a signature payload and repack: verify_signatures=True MUST fail closed.
    bad_dir = tmp_path / "bad-sig.auditum.d"
    auditum.unpack(signed_path, bad_dir)
    sig_files = sorted((bad_dir / "signatures").glob("*.sig.json"))
    assert sig_files
    sig_file = sig_files[0]
    sig_obj = json.loads(sig_file.read_text(encoding="utf-8"))
    raw_sig = bytearray(sig_obj["signature"].encode("ascii"))
    raw_sig[0] = ord("B") if raw_sig[0] == ord("A") else ord("A")
    sig_obj["signature"] = raw_sig.decode("ascii")
    bad_sig_bytes = auditum.jcs.canonicalize_bytes(sig_obj)
    sig_file.write_bytes(bad_sig_bytes)
    sig_rel = sig_file.relative_to(bad_dir).as_posix()
    manifest_path = bad_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["entries"][sig_rel]["sha256"] = hashlib.sha256(bad_sig_bytes).hexdigest()
    manifest["entries"][sig_rel]["bytes"] = len(bad_sig_bytes)
    manifest_path.write_bytes(auditum.jcs.canonicalize_bytes(manifest))
    bad_path = tmp_path / "bad-sig.auditum"
    auditum.pack(bad_dir, bad_path, verify_signatures=False)

    with pytest.raises(ValueError, match="signature|Signature|INVALID"):
        restore(bad_path, archive_store, verify_signatures=True)
