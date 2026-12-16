import hashlib
import io
import sys
import wave
from pathlib import Path

import pytest
from listening_stack import atomic, omni
from listening_stack.omni_fixture import render


def test_reference():
    data, view = render()
    assert (
        hashlib.sha256(data).hexdigest()
        == "e5458c7fa7ea1222b7d5951b8d2c37ef47c1be4e7a608e3e3e1b3bb222cac11d"
    )
    assert view == "94e753cf823c59d28f87d992efddefb64c4c9528493ab0f97ab7a27f3e644e41"
    with wave.open(io.BytesIO(data)) as stream:
        assert stream.getparams()[:4] == (1, 2, 16000, 960000)
    lock = Path(omni.__file__).with_name("omni-requirements.txt")
    assert (
        omni.sha(lock)
        == "7a1de39662aeaa2d5ce7e12bcbfd1a940ad2b92c3ac4032f8b946178f65e4096"
    )


def test_requires_opt_in(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["tool", "--root", "release", "validate"])
    with pytest.raises(SystemExit):
        omni.main()


def row(task, identifier):
    return {"task": task, "manifest": {"id": identifier}}


def test_preserve_other_rows_and_first_default():
    one = row("same", "first")
    two = row("same", "second")
    other = row("other", "third")
    current = {"deployments": [one, two, other], "version": 1}
    update = {**two, "new": True}
    assert omni.merge(current, update, True) == {
        "deployments": [one, update, other],
        "version": 1,
    }
    assert current["deployments"] == [one, two, other]
    assert (
        omni.merge(current, row("same", "fourth"), False)["deployments"][:3]
        == current["deployments"]
    )
    for entry, replace in [
        (update, False),
        (row("x", "second"), True),
        (row("x", "missing"), True),
    ]:
        with pytest.raises(ValueError):
            omni.merge(current, entry, replace)


@pytest.mark.parametrize("stage", ["flush", "check", "replace"])
def test_interruption_before_commit(tmp_path, monkeypatch, stage):
    path = tmp_path / "selection"
    path.write_bytes(b"old")

    def stop(*args):
        raise KeyboardInterrupt

    if stage != "check":
        monkeypatch.setattr(
            atomic.os, {"flush": "fsync", "replace": "replace"}[stage], stop
        )
    with pytest.raises(KeyboardInterrupt):
        atomic.publish(path, b"new", check=stop if stage == "check" else None)
    assert path.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [path]


def test_private_staging(tmp_path):
    path = tmp_path / "selection"
    atomic.publish(path, b"new", check=lambda stage: stage.read_bytes())
    assert path.stat().st_mode & 0o777 == 0o600
