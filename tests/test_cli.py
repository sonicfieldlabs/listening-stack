from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from listening_stack.cli import main  # noqa: E402


class CliTests(unittest.TestCase):
    def test_models_json(self):
        output = StringIO()
        with redirect_stdout(output):
            main(["models", "--json"])
        self.assertIn("moss-4b-instruct", output.getvalue())
        self.assertIn("stable-small-sfx", output.getvalue())

    def test_noninteractive_dry_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = StringIO()
            with redirect_stdout(output):
                main(
                    [
                        "install",
                        "--component",
                        "full",
                        "--no-models",
                        "--root",
                        str(Path(temporary) / "stack"),
                        "--yes",
                        "--dry-run",
                    ]
                )
            self.assertIn("Dry run complete", output.getvalue())
            self.assertIn("Oída v0.20.0", output.getvalue())
            self.assertIn("GERM v0.9.0", output.getvalue())
            self.assertIn("MASA v0.2.0", output.getvalue())
            self.assertIn("Cosmoaudition v0.2.0", output.getvalue())
            self.assertIn("cosmo/signal-catalog/v0.2", output.getvalue())
            self.assertIn("oida/gateway/v0.6", output.getvalue())
            self.assertIn("akouo/v0.9", output.getvalue())
            self.assertIn("earworm/v0.7", output.getvalue())
            self.assertIn("akousma_schema: 1.6", output.getvalue())
            self.assertIn("earworm/auditum/v2", output.getvalue())
            self.assertIn("akousmata/v0.7", output.getvalue())

    def test_noninteractive_default_is_core_without_germ(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = StringIO()
            with redirect_stdout(output):
                main(
                    [
                        "install",
                        "--no-models",
                        "--root",
                        str(Path(temporary) / "stack"),
                        "--yes",
                        "--dry-run",
                    ]
                )
            plan = output.getvalue()
            self.assertIn("Listening core", plan)
            self.assertIn("Oída v0.20.0", plan)
            self.assertNotIn("GERM v0.9.0", plan)
            self.assertNotIn("Khipu v0.15.1", plan)
            self.assertNotIn("MASA v0.2.0", plan)
            self.assertNotIn("Cosmoaudition v0.2.0", plan)

    def test_khipu_profile_dry_run_includes_khipu_and_contracts(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = StringIO()
            with redirect_stdout(output):
                main(
                    [
                        "install",
                        "--component",
                        "khipu",
                        "--no-models",
                        "--root",
                        str(Path(temporary) / "stack"),
                        "--yes",
                        "--dry-run",
                    ]
                )
            plan = output.getvalue()
            self.assertIn("Listening core + optional Khipu", plan)
            self.assertIn("Oída v0.20.0", plan)
            self.assertIn("Khipu v0.15.1", plan)
            self.assertIn("khipu/runtime/v1", plan)
            self.assertNotIn("GERM v0.9.0", plan)

    def test_models_and_no_models_are_mutually_exclusive(self):
        with self.assertRaises(SystemExit) as raised:
            main(["install", "--models", "none", "--no-models"])
        self.assertEqual(raised.exception.code, 2)

    def test_status_target_is_forwarded(self):
        output = StringIO()
        with (
            patch(
                "listening_stack.cli.runtime_status",
                return_value={"component": "full", "oida": {"running": False}},
            ) as mocked,
            redirect_stdout(output),
        ):
            main(["status", "oida", "--root", "/tmp/listening-stack-test"])
        mocked.assert_called_once_with(
            Path("/tmp/listening-stack-test").resolve(), "oida"
        )
        self.assertIn("component: full", output.getvalue())

    def test_json_doctor_failure_has_nonzero_exit(self):
        result = {
            "ok": False,
            "summary": {"pass": 0, "info": 0, "warn": 0, "fail": 1},
            "checks": [],
            "runtime": {},
        }
        output = StringIO()
        with (
            patch("listening_stack.cli.run_doctor", return_value=result),
            redirect_stdout(output),
            self.assertRaises(SystemExit) as raised,
        ):
            main(["doctor", "--json"])
        self.assertEqual(raised.exception.code, 1)
        self.assertIn('"ok": false', output.getvalue())

    def test_restore_memory_cli_forwards_default_and_auditum_flags(self):
        bundle = Path("/tmp/sample.auditum")
        store = Path("/tmp/current-store")
        expected = {
            "contract": "listening-stack/memory-restore/v1",
            "source_format": "auditum/1",
            "projection": "redacted",
            "archive_only": True,
            "outcome": "imported",
        }
        output = StringIO()
        with (
            patch(
                "listening_stack.memory_restore.restore", return_value=expected
            ) as mocked,
            redirect_stdout(output),
        ):
            main(["restore-memory", str(bundle), "--store", str(store)])
        mocked.assert_called_once_with(
            bundle, store, verify_signatures=False, archive_only=False
        )
        self.assertIn('"projection": "redacted"', output.getvalue())

        output_flags = StringIO()
        with (
            patch(
                "listening_stack.memory_restore.restore", return_value=expected
            ) as mocked_flags,
            redirect_stdout(output_flags),
        ):
            main(
                [
                    "restore-memory",
                    str(bundle),
                    "--store",
                    str(store),
                    "--archive-only",
                    "--verify-signatures",
                ]
            )
        mocked_flags.assert_called_once_with(
            bundle, store, verify_signatures=True, archive_only=True
        )
        self.assertIn('"archive_only": true', output_flags.getvalue())


if __name__ == "__main__":
    unittest.main()
