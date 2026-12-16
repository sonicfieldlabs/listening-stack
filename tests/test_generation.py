import json
import pytest
from listening_stack import generation


def test_generation_rejects_unreviewed_artifacts(tmp_path):
    (tmp_path / "upstream.json").write_text(
        json.dumps({"revision": "unreviewed", "runtime_commit": "x"})
    )
    with pytest.raises(ValueError, match="Unreviewed"):
        generation.prepare(tmp_path, tmp_path, tmp_path / "receipt.json")


def test_generation_needs_all_runtime_cases_and_exact_worker(tmp_path, monkeypatch):
    (tmp_path / "upstream.json").write_text(
        json.dumps({"revision": generation.PIN, "runtime_commit": generation.RUNTIME})
    )
    monkeypatch.setattr(
        generation.subprocess, "check_output", lambda *a, **k: generation.RUNTIME
    )
    worker = tmp_path / "server/ace/worker.py"
    worker.parent.mkdir(parents=True)
    worker.write_text("worker")
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps({"worker_sha256": "old", "rows": []}))
    with pytest.raises(ValueError, match="Worker differs"):
        generation.prepare(tmp_path, tmp_path, receipt)
    receipt.write_text(
        json.dumps({"worker_sha256": generation.sha(worker), "rows": []})
    )
    with pytest.raises(ValueError, match="evaluations did not pass"):
        generation.prepare(tmp_path, tmp_path, receipt)


def test_export_markers_follow_target_not_installer(tmp_path):
    from listening_stack.ace_build import resolve

    marker = "platform_machine != 'arm64' or sys_platform != 'darwin'"
    export = f"./nano-vllm ; {marker}\nexample==1 ; python_version < '3.13'\nskip==2 ; python_version >= '3.13'"
    target = dict(
        platform_machine="arm64", sys_platform="darwin", python_version="3.12"
    )
    assert resolve(export, tmp_path, target) == (
        ["example==1"],
        [
            dict(
                dependency="./nano-vllm", marker=marker, reason="marker evaluated false"
            )
        ],
    )
    with pytest.raises(ValueError, match="Unresolved"):
        resolve(export, tmp_path, {**target, "sys_platform": "linux"})
    with pytest.raises(ValueError, match="Unresolved"):
        resolve("../outside", tmp_path, target)


def test_checkout_must_be_clean_and_pinned(tmp_path, monkeypatch):
    monkeypatch.setattr(
        generation.subprocess, "check_output", lambda *a, **k: generation.RUNTIME
    )
    with pytest.raises(ValueError, match="checkout changed"):
        generation.checkout(tmp_path)
