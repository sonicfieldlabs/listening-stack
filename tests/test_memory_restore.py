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
    source_root=tmp_path/"source"; target_root=tmp_path/"current"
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
        archive = tmp_path / "sfl.auditum"
        source.export_record_as_auditum(rec["akousma_id"], output_path=archive)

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
        assert target.get(rec["akousma_id"]) is not None
        assert target.get_auditum(res1["genesis_id"]) is not None
        assert prior_ledger_ids <= {r["receipt_id"] for r in target.forgetting_receipts()}

    # 2. Retry idempotency
    res2 = restore(archive, target_root)
    assert res2["outcome"] == "reused"
    assert res2["current_ledger_sha256"] == res1["current_ledger_sha256"]

    # 3. Monotonic forgetting refusal after forgetting the restored akousma_id
    with akousma.AkousmataStore(target_root) as target:
        target.forget_with_receipt(rec["akousma_id"], actor="owner", reason="consent withdrawn")
    with pytest.raises(ValueError, match="forgetting"):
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
        with pytest.raises(ValueError, match="forgetting"):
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
