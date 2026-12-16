"""Run the unit or owner integration partition against installed packages."""

import argparse
import importlib
import importlib.util
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import listening_stack

OWNER_TESTS = (
    "tests/test_memory_restore.py",
    "tests/test_planner_evaluation.py",
    "tests/test_situated_owner_qualification.py",
    "tests/test_phase17_tools.py",
    "tests/test_situated_qualification.py",
    "tests/test_representation_cohort.py",
    "tests/test_research_cohort.py",
)
OWNERS = ("oida", "akousma", "akousmata_app", "akouo_contract")


KHIPU_TESTS = (
    "tests/test_inscriptions.py",
    "tests/test_c1_owner_boundaries.py",
    "tests/test_eco_bridge.py",
    "tests/test_train_owner_cohort.py",
)


class RequiredModules:
    """Keep absolute paths because pytest can omit the class name outside its root."""

    def __init__(self, paths):
        self.missing = {Path(path).resolve() for path in paths}

    def pytest_runtest_makereport(self, item, call):
        if call.when == "call" and call.excinfo is None:
            self.missing.discard(item.path.resolve())

    def check(self, report):
        skipped = report.findall(".//skipped")
        if not report.findall(".//testcase") or skipped or self.missing:
            raise RuntimeError(
                "Expected every selected module and zero skips. "
                f"Missing modules: {sorted(self.missing)}. Skips: {len(skipped)}"
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope", choices=("unit", "owners", "research", "integrated"))
    parser.add_argument("--junitxml", required=True)
    parser.add_argument(
        "--khipu-root", type=Path, help="Matching Khipu source snapshot with tests"
    )
    args = parser.parse_args()
    if args.scope == "integrated":
        if not args.khipu_root:
            parser.error("integrated requires --khipu-root")
        os.environ["LISTENING_STACK_TEST_PROFILE"] = "integrated"
        os.environ["LISTENING_STACK_REQUIRE_RESEARCH"] = "1"
        os.environ.pop("PYTEST_ADDOPTS", None)
    elif args.khipu_root:
        parser.error("--khipu-root only applies to integrated")
    prefix = Path(sys.prefix).resolve()
    modules = {"listening_stack": listening_stack}
    if args.scope == "integrated":
        modules["khipu"] = importlib.import_module("khipu")
    for name in OWNERS:
        if args.scope == "unit":
            if importlib.util.find_spec(name) is not None:
                raise RuntimeError(
                    "Unit tests require the test extra only; found ambient owner "
                    + name
                )
        else:
            modules[name] = importlib.import_module(name)
    for name, module in modules.items():
        if not Path(module.__file__).resolve().is_relative_to(prefix):
            raise RuntimeError("Expected an installed package: " + name)
    root = Path(__file__).resolve().parents[1]
    if args.scope == "integrated":
        selection = [str(root / path) for path in OWNER_TESTS]
        selection.extend(str(args.khipu_root.resolve() / path) for path in KHIPU_TESTS)
    elif args.scope == "research":
        os.environ["LISTENING_STACK_REQUIRE_RESEARCH"] = "1"
        selection = [str(root / path) for path in OWNER_TESTS if "cohort" in path]
    else:
        selection = (
            [str(root / path) for path in OWNER_TESTS]
            if args.scope == "owners"
            else [
                str(root / "tests"),
                *["--ignore=" + str(root / path) for path in OWNER_TESTS],
            ]
        )
    required = (
        RequiredModules(selection) if args.scope in ("research", "integrated") else None
    )
    result = pytest.main(
        [
            "-q",
            "-ra",
            "-p",
            "no:cacheprovider",
            *selection,
            "--junitxml",
            args.junitxml,
        ],
        plugins=[required] if required else [],
    )
    for name, module in tuple(sys.modules.items()):
        if any(
            name == package or name.startswith(package + ".") for package in modules
        ):
            path = getattr(module, "__file__", None)
            if path and not Path(path).resolve().is_relative_to(prefix):
                raise RuntimeError("Tests escaped to sibling source: " + name)
    if required and result == 0:
        required.check(ET.parse(args.junitxml))
    return result


if __name__ == "__main__":
    raise SystemExit(main())
