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
