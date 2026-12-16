"""Qualification must fail closed for an incomplete run or a spurious green test report."""

import runpy
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def test_integrated_requires_every_module_and_no_skips(tmp_path):
    required = runpy.run_path(str(SCRIPTS / "check_tests.py"))["RequiredModules"]
    module = tmp_path / "test_owner.py"
    coverage = required([module])
    passed = ET.fromstring("<testsuite><testcase/></testsuite>")
    with pytest.raises(RuntimeError, match="test_owner"):
        coverage.check(passed)
    item = SimpleNamespace(path=module)
    coverage.pytest_runtest_makereport(item, SimpleNamespace(when="setup"))
    with pytest.raises(RuntimeError, match="test_owner"):
        coverage.check(passed)
    coverage.pytest_runtest_makereport(item, SimpleNamespace(when="call", excinfo=None))
    coverage.check(passed)
    for xml in (
        "<testsuite/>",
        "<testsuite><testcase><skipped/></testcase></testsuite>",
    ):
        with pytest.raises(RuntimeError):
            coverage.check(ET.fromstring(xml))


@pytest.mark.parametrize(
    ("change", "elapsed", "reason"),
    [
        ({"failed": 1}, 26, "failure"),
        ({"moves": 2}, 26, "move count"),
        ({"state": "interrupted"}, 26, "interrupted"),
        ({"windows": 2, "moves": 2}, 26, "number of listenings"),
        ({"end": "stopped"}, 26, "Premature"),
        ({}, 10, "Premature"),
        ({}, 380, "Observation gap"),
        ({}, 26, None),
    ],
)
def test_endurance_requires_completed_windows_and_elapsed_time(
    monkeypatch, change, elapsed, reason
):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    observe = runpy.run_path(str(SCRIPTS / "qualify_endurance.py"))["observe"]
    monkeypatch.setitem(
        observe.__globals__, "time", SimpleNamespace(monotonic=lambda: elapsed)
    )
    detail = {
        "state": "ended",
        "windows": 3,
        "sounds": 3,
        "moves": 3,
        "failed": 0,
        "end": "time_passed",
    }

    def request(path):
        if path.endswith("/brief"):
            return {"session": "trial", "heard": {"windows": 3}}
        return {**detail, **change}

    if reason:
        with pytest.raises(RuntimeError, match=reason):
            observe(request, "trial", 0, 26, 10, lambda *_a, **_kw: None)
    else:
        assert observe(request, "trial", 0, 26, 10, lambda *_a, **_kw: None) == 3
