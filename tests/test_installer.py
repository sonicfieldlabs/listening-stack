from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from listening_stack.catalog import Repository  # noqa: E402
from listening_stack.installer import (  # noqa: E402
    HF_CLI_VERSION,
    STATE_CONTRACT,
    Installer,
    Selection,
    load_state,
    state_path,
)
from listening_stack.system import Runner  # noqa: E402


class InstallerTests(unittest.TestCase):
    def selection(self, root, **changes):
        values = {
            "component": "core",
            "model_keys": [],
            "integrations": [],
            "provider": "auto",
            "root": Path(root),
            "accept_model_terms": False,
            "install_system_dependencies": True,
        }
        values.update(changes)
        return Selection(**values)

    def test_dry_run_model_free_install_has_no_filesystem_effect(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "install"
            state = Installer(
                self.selection(root), Runner(dry_run=True, quiet=True)
            ).install()
            self.assertEqual(state["schema_version"], 2)
            self.assertEqual(state["contract"], STATE_CONTRACT)
            self.assertEqual(state["profile"], "core")
            self.assertEqual(state["component"], "core")
            self.assertEqual(
                state["components"], ["earworm", "akouo", "akousmata", "oida"]
            )
            self.assertEqual(state["optional_components"], [])
            self.assertEqual(state["installer_version"], __import__("listening_stack").__version__)
            self.assertEqual(state["germ_interoperability"], {})
            self.assertEqual(state["contracts"]["gateway"], "oida/gateway/v0.6")
            self.assertEqual(
                state["contracts"]["listening_context"],
                "akouo/listening-context/v2",
            )
            self.assertEqual(
                state["environment"]["AKOUSMATA_PATH"],
                str(Path(state["root"]) / "data" / "akousmata"),
            )
            self.assertNotIn("GERM_ENABLE_CLOUD_VISION", state["environment"])
            self.assertNotIn("OIDA_GERM_URL", state["environment"])
            self.assertNotIn("germ", state["commits"])
            self.assertFalse(root.exists())

    def test_full_profile_explicitly_includes_germ_boundaries(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "install"
            state = Installer(
                self.selection(root, component="full"),
                Runner(dry_run=True, quiet=True),
            ).install()
            self.assertEqual(state["profile"], "full")
            self.assertEqual(state["optional_components"], ["germ"])
            self.assertIn("germ", state["components"])
            self.assertEqual(
                state["germ_interoperability"]["repositories"]["masa"]["version"],
                "0.2.0",
            )
            self.assertEqual(
                state["germ_interoperability"]["repositories"]["cosmoaudition"][
                    "version"
                ],
                "0.2.0",
            )
            self.assertEqual(
                state["germ_interoperability"]["contracts"][
                    "cosmoaudition_signal_catalog"
                ],
                "cosmo/signal-catalog/v0.2",
            )
            self.assertEqual(state["environment"]["GERM_ENABLE_CLOUD_VISION"], "0")
            self.assertEqual(
                state["environment"]["OIDA_GERM_URL"], "http://127.0.0.1:5178"
            )
            self.assertEqual(
                set(state["environment"]["GERM_ALLOWED_INPUT_ROOTS"].split(",")),
                {
                    str(Path(state["root"]) / "data" / "germ"),
                    str(Path(state["root"]) / "data" / "audio"),
                    str(Path(state["root"]) / "data" / "akousmata"),
                },
            )
            self.assertEqual(
                set(state["environment"]["GERM_ALLOWED_MODEL_ROOTS"].split(",")),
                {
                    str(Path(state["root"]) / "vendor" / "stable-audio-3"),
                    str(Path(state["root"]) / "models"),
                    str(Path(state["root"]) / "data" / "germ"),
                },
            )
            self.assertFalse(root.exists())

    def test_germ_only_profile_does_not_configure_oida(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "install"
            state = Installer(
                self.selection(root, component="germ"),
                Runner(dry_run=True, quiet=True),
            ).install()
            environment = state["environment"]
            self.assertEqual(state["components"], ["germ"])
            self.assertNotIn("OIDA_HOST", environment)
            self.assertNotIn("GERM_OIDA_URL", environment)
            self.assertNotIn(
                str(Path(state["root"]) / "data" / "audio"),
                environment["GERM_ALLOWED_INPUT_ROOTS"].split(","),
            )

    def test_khipu_profile_includes_core_and_khipu_without_germ(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "install"
            state = Installer(
                self.selection(root, component="khipu"),
                Runner(dry_run=True, quiet=True),
            ).install()
            self.assertEqual(state["profile"], "khipu")
            self.assertEqual(state["optional_components"], ["khipu"])
            self.assertEqual(
                state["components"], ["earworm", "akouo", "akousmata", "oida", "khipu"]
            )
            self.assertEqual(state["khipu_contracts"]["runtime"], "khipu/runtime/v1")
            self.assertEqual(
                state["environment"]["KHIPU_WORKSPACES"],
                str(Path(state["root"]) / "data" / "khipu"),
            )
            self.assertEqual(state["environment"]["KHIPU_PORT"], "5288")
            self.assertNotIn("GERM_HOST", state["environment"])
            self.assertFalse(root.exists())

    def test_gated_weights_require_explicit_confirmation(self):
        with tempfile.TemporaryDirectory() as temporary:
            selection = self.selection(
                temporary,
                component="germ",
                model_keys=["stable-small-sfx"],
                provider="python",
            )
            with self.assertRaisesRegex(ValueError, "gated"):
                Installer(selection, Runner(dry_run=True, quiet=True)).install()

    def test_mlx_is_rejected_away_from_apple_silicon(self):
        from unittest.mock import patch

        with (
            tempfile.TemporaryDirectory() as temporary,
            patch("listening_stack.installer.is_apple_silicon", return_value=False),
        ):
            selection = self.selection(
                temporary,
                component="germ",
                model_keys=["stable-small-sfx"],
                provider="mlx",
                accept_model_terms=True,
            )
            with self.assertRaisesRegex(ValueError, "Apple Silicon"):
                Installer(selection, Runner(dry_run=True, quiet=True)).install()

    def test_duplicate_models_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            selection = self.selection(
                Path(temporary) / "stack",
                component="core",
                model_keys=["moss-4b-instruct", "moss-4b-instruct"],
            )
            with self.assertRaisesRegex(ValueError, "duplicates"):
                Installer(selection, Runner(dry_run=True, quiet=True)).install()

    def test_existing_git_repository_is_not_an_install_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "project"
            (root / ".git").mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "existing Git repository"):
                Installer(
                    self.selection(root), Runner(dry_run=True, quiet=True)
                ).install()

    def test_load_state_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "stack"
            path = state_path(root)
            path.parent.mkdir(parents=True)
            target = Path(temporary) / "state.json"
            target.write_text("{}", encoding="utf-8")
            path.symlink_to(target)
            with self.assertRaisesRegex(ValueError, "Refusing symlinked"):
                load_state(root)

    def test_load_state_accepts_legacy_component_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "stack"
            path = state_path(root)
            path.parent.mkdir(parents=True)
            path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "component": "oida",
                        "environment": {},
                        "commits": {},
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(load_state(root)["component"], "oida")

    def test_load_state_rejects_tampered_v2_profile_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "stack"
            path = state_path(root)
            path.parent.mkdir(parents=True)
            state = {
                "schema_version": 2,
                "contract": STATE_CONTRACT,
                "profile": "core",
                "component": "core",
                "components": ["earworm", "akouo", "akousmata", "oida"],
                "core_components": ["earworm", "akouo", "akousmata", "oida"],
                "optional_components": ["germ"],
                "environment": {},
                "commits": {},
                "contracts": {},
                "repositories": {},
            }
            path.write_text(json.dumps(state), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "profile metadata"):
                load_state(root)

    def test_load_state_rejects_malformed_germ_interoperability_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "stack"
            path = state_path(root)
            path.parent.mkdir(parents=True)
            state = {
                "schema_version": 2,
                "contract": STATE_CONTRACT,
                "profile": "core",
                "component": "core",
                "components": ["earworm", "akouo", "akousmata", "oida"],
                "core_components": ["earworm", "akouo", "akousmata", "oida"],
                "optional_components": [],
                "environment": {},
                "commits": {},
                "contracts": {},
                "repositories": {},
                "germ_interoperability": "not structured metadata",
            }
            path.write_text(json.dumps(state), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "interoperability metadata"):
                load_state(root)

    def test_install_root_inside_git_repository_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            (project / ".git").mkdir(parents=True)
            root = project / "nested" / "stack"
            with self.assertRaisesRegex(
                ValueError, "inside an existing Git repository"
            ):
                Installer(
                    self.selection(root), Runner(dry_run=True, quiet=True)
                ).install()

    def test_symlinked_managed_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "stack"
            outside = Path(temporary) / "outside"
            root.mkdir()
            outside.mkdir()
            (root / "models").symlink_to(outside, target_is_directory=True)
            installer = Installer(self.selection(root), Runner(quiet=True))
            with self.assertRaisesRegex(RuntimeError, "symlinked managed directory"):
                installer._make_directories()

    def test_python_provider_prepares_both_germ_and_official_workflows(self):
        with tempfile.TemporaryDirectory() as temporary:
            selection = self.selection(
                Path(temporary) / "stack",
                component="germ",
                model_keys=["stable-small-sfx"],
                provider="python",
                accept_model_terms=True,
            )
            installer = Installer(selection, Runner(dry_run=True, quiet=True))
            with patch.object(installer.runner, "run") as run:
                installer._sync_applications()
            self.assertEqual(run.call_count, 2)
            germ_call, official_call = run.call_args_list
            self.assertIn("python-provider", germ_call.args[0])
            self.assertEqual(germ_call.kwargs["cwd"], installer.src_root / "germ")
            self.assertIn("ui", official_call.args[0])
            self.assertIn("lora", official_call.args[0])
            self.assertEqual(
                official_call.kwargs["cwd"], installer.vendor_root / "stable-audio-3"
            )

    def test_existing_wrong_hf_cli_version_is_replaced(self):
        with tempfile.TemporaryDirectory() as temporary:
            installer = Installer(
                self.selection(Path(temporary) / "stack"), Runner(quiet=True)
            )
            binary = Path(installer.hf)
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/sh\n", encoding="utf-8")
            binary.chmod(0o755)
            with (
                patch.object(
                    installer.runner,
                    "capture",
                    side_effect=["1.0.0", HF_CLI_VERSION],
                ),
                patch.object(installer.runner, "run") as run,
            ):
                installer._ensure_hf()
            self.assertIn("--force", run.call_args.args[0])
            self.assertIn("huggingface_hub==%s" % HF_CLI_VERSION, run.call_args.args[0])

    def test_repository_checkout_fetches_and_verifies_exact_revision(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            source = temporary_path / "source"
            source.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=source, check=True)
            subprocess.run(
                ["git", "config", "user.email", "test@example.invalid"],
                cwd=source,
                check=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Listening Stack Tests"],
                cwd=source,
                check=True,
            )
            (source / "README.md").write_text("fixture\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=source, check=True)
            subprocess.run(["git", "commit", "-qm", "fixture"], cwd=source, check=True)
            revision = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=source, text=True
            ).strip()
            destination = temporary_path / "installed"
            repository = Repository(
                key="fixture",
                name="Fixture",
                url=source.as_uri(),
                ref="main",
                revision=revision,
            )
            installer = Installer(
                self.selection(temporary_path / "stack"), Runner(quiet=True)
            )
            installed = installer._install_repository(repository, destination)
            self.assertEqual(installed, revision)
            self.assertEqual(
                subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=destination, text=True
                ).strip(),
                revision,
            )

    def test_repository_checkout_recovers_empty_interrupted_git_init(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            source = temporary_path / "source"
            source.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=source, check=True)
            subprocess.run(
                ["git", "config", "user.email", "test@example.invalid"],
                cwd=source,
                check=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Listening Stack Tests"],
                cwd=source,
                check=True,
            )
            (source / "README.md").write_text("fixture\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=source, check=True)
            subprocess.run(["git", "commit", "-qm", "fixture"], cwd=source, check=True)
            revision = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=source, text=True
            ).strip()
            destination = temporary_path / "interrupted"
            subprocess.run(["git", "init", "-q", str(destination)], check=True)
            repository = Repository(
                key="fixture",
                name="Fixture",
                url=source.as_uri(),
                ref="main",
                revision=revision,
            )
            installer = Installer(
                self.selection(temporary_path / "stack"), Runner(quiet=True)
            )
            self.assertEqual(
                installer._install_repository(repository, destination), revision
            )


    def test_hf_managed_symlink_is_reused_but_foreign_target_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "stack"
            runner = Runner(quiet=True)
            installer = Installer(self.selection(root), runner)
            binary = Path(installer.hf)
            target = root / ".listening-stack/tools/huggingface-hub/bin/hf"
            binary.parent.mkdir(parents=True)
            target.parent.mkdir(parents=True)
            target.write_text("#!/bin/sh\n")
            target.chmod(0o755)
            binary.symlink_to(target)
            with patch.object(runner, "capture", return_value="hf " + HF_CLI_VERSION), patch.object(runner, "run") as run:
                installer._ensure_hf()
                run.assert_not_called()
            binary.unlink()
            foreign = Path(temporary) / "foreign-hf"
            foreign.write_text("#!/bin/sh\n")
            binary.symlink_to(foreign)
            with self.assertRaisesRegex(RuntimeError, "unselected"):
                installer._ensure_hf()

    def test_hf_managed_path_cannot_redirect_through_symlinked_parent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "stack"
            installer = Installer(self.selection(root), Runner(quiet=True))
            binary = Path(installer.hf)
            binary.parent.mkdir(parents=True)
            foreign = Path(temporary).resolve() / "elsewhere"
            (foreign / "huggingface-hub/bin").mkdir(parents=True)
            (foreign / "huggingface-hub/bin/hf").write_text("fixture")
            (root / ".listening-stack/tools").symlink_to(foreign, target_is_directory=True)
            binary.symlink_to(root / ".listening-stack/tools/huggingface-hub/bin/hf")
            with self.assertRaisesRegex(RuntimeError, "unselected"):
                installer._ensure_hf()

    def test_khipu_state_loads_with_khipu_optional_component(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "stack"
            selection = self.selection(
                root,
                component="khipu",
                provider="none",
                install_system_dependencies=False,
            )
            installer = Installer(selection, Runner(quiet=True))
            installer._make_directories()
            env = installer._environment()
            installer._write_state(env)
            loaded = load_state(root)
            self.assertEqual(loaded["profile"], "khipu")
            self.assertEqual(loaded["optional_components"], ["khipu"])

    def test_khipu_builds_frontends_before_uv_sync_when_dist_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "stack"
            selection = self.selection(
                root,
                component="khipu",
                provider="none",
                install_system_dependencies=False,
            )
            runner = Runner(quiet=True)
            installer = Installer(selection, runner)
            khipu_dir = root / "src" / "khipu"
            (khipu_dir / "scripts").mkdir(parents=True)
            (khipu_dir / "scripts" / "build_frontends.mjs").write_text("// stub\n")
            calls = []
            with patch.object(
                runner, "run", side_effect=lambda cmd, cwd=None, **kw: calls.append((cmd, cwd))
            ):
                installer._sync_applications()
            khipu_calls = [cmd for cmd, cwd in calls if cwd == khipu_dir]
            self.assertEqual(len(khipu_calls), 3)
            self.assertIn("ci", khipu_calls[0])
            self.assertIn("scripts/build_frontends.mjs", khipu_calls[1])
            self.assertIn("sync", khipu_calls[2])


if __name__ == "__main__":
    unittest.main()
