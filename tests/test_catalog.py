from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from listening_stack.catalog import (  # noqa: E402
    ACCOUNTABLE_LISTENING_CONTRACTS,
    GERM_INTEROPERABILITY_CONTRACTS,
    GERM_INTEROPERABILITY_REPOSITORIES,
    MEMORY_ACCOUNT_CAPABILITIES,
    MODELS,
    REPOSITORIES,
    memory_guidance,
    planned_disk_gb,
    preset_models,
    refresh_model_sizes,
    selected_models,
    source_keys,
)


class CatalogTests(unittest.TestCase):
    def test_recommended_core_set_excludes_germ(self):
        models = selected_models(preset_models("core", "recommended"))
        self.assertEqual({model.application for model in models}, {"oida"})
        self.assertNotIn("germ", source_keys("core"))

    def test_recommended_full_set_covers_both_apps(self):
        models = selected_models(preset_models("full", "recommended"))
        self.assertEqual({model.application for model in models}, {"oida", "germ"})

    def test_all_set_contains_every_public_choice(self):
        self.assertEqual(set(preset_models("full", "all")), set(MODELS))

    def test_memory_is_summed_only_for_concurrent_apps(self):
        models = selected_models(preset_models("full", "all"))
        single, concurrent = memory_guidance(models)
        self.assertEqual(single, 48)
        self.assertEqual(concurrent, 72)

    def test_disk_plan_includes_runtime_reserve(self):
        self.assertEqual(planned_disk_gb("full", []), 14)
        self.assertGreater(planned_disk_gb("full", list(MODELS.values())), 90)

    def test_unknown_model_is_rejected(self):
        with self.assertRaises(ValueError):
            selected_models(["not-a-model"])

    def test_release_compatibility_set_is_immutable(self):
        self.assertEqual(REPOSITORIES["oida"].version, "0.19.0")
        self.assertEqual(REPOSITORIES["germ"].version, "0.8.1")
        self.assertEqual(REPOSITORIES["akouo"].version, "0.9.3")
        self.assertEqual(REPOSITORIES["akouo"].distribution_version, "0.13.2")
        self.assertEqual(REPOSITORIES["earworm"].version, "0.9.1")
        self.assertEqual(REPOSITORIES["earworm"].distribution_version, "0.11.1")
        self.assertEqual(REPOSITORIES["akousmata"].version, "0.10.2")
        self.assertEqual(REPOSITORIES["khipu"].version, "0.15.0")
        self.assertEqual(
            {key: repository.revision for key, repository in REPOSITORIES.items()},
            {
                "oida": "41b50ec54d0ace4f179ea9945bb9e1425577cc8e",
                "germ": "77ddd6764a09fdb5545a7fa22242ba267463c3a9",
                "akouo": "f9d2348a463204e2e767936e08d6b4d0796e4547",
                "earworm": "f9b8f9bc6d2131be8e33b18328918d5cc688e64d",
                "akousmata": "86ab136550452b7454be20e31bb0f9130e38afe0",
                "khipu": "4ed18f2978b2c4051a3d49be341a957c592d49f7",
            },
        )
        for repository in REPOSITORIES.values():
            self.assertEqual(len(repository.revision), 40)
            int(repository.revision, 16)

    def test_germ_interoperability_releases_and_contracts_are_immutable(self):
        self.assertEqual(
            {
                key: (repository.version, repository.revision)
                for key, repository in GERM_INTEROPERABILITY_REPOSITORIES.items()
            },
            {
                "masa": (
                    "0.2.0",
                    "a967339d77cb7adfb977061e6f3299ff27e55619",
                ),
                "cosmoaudition": (
                    "0.2.0",
                    "d56e76a2be7b3385fc3b0ce5a9f3b307f502b4f6",
                ),
            },
        )
        self.assertEqual(
            GERM_INTEROPERABILITY_CONTRACTS,
            {
                "masa_version": "0.2.0",
                "masa_matter_record": (
                    "https://masa.sonicfield.org/schemas/0.2.0/"
                    "matter-record.schema.json"
                ),
                "masa_processing_request": (
                    "https://masa.sonicfield.org/schemas/0.2.0/"
                    "processing-request.schema.json"
                ),
                "cosmoaudition_version": "0.2.0",
                "cosmoaudition_bridge": "cosmoaudition-germ/v0.2",
                "cosmoaudition_modulation": "cosmo/modulation/v0.2",
                "cosmoaudition_signal_catalog": "cosmo/signal-catalog/v0.2",
            },
        )

    def test_accountable_listening_contracts_have_one_recorded_owner(self):
        self.assertEqual(
            ACCOUNTABLE_LISTENING_CONTRACTS,
            {
                "gateway": "oida/gateway/v0.6",
                "host_perception": "oida/host-perception/v0.4",
                "listening_event": "oida/listening-event/v0.3",
                "route_outcome": "oida/route-outcome/v0.1",
                "listening_context": "akouo/listening-context/v2",
                "akouo": "akouo/v0.9",
                "earworm": "earworm/v0.7",
                "akousma_schema": "1.6",
                "auditum": "earworm/auditum/v2",
                "akousmata": "akousmata/v0.7",
            },
        )

    def test_memory_account_capabilities_are_read_only_manifest_invariants(self):
        self.assertEqual(
            MEMORY_ACCOUNT_CAPABILITIES,
            {
                "separate_human_and_machine_records": True,
                "classification_source": "auditum.listenings[].listener_type",
                "human_revisions": "additive_new_record",
                "machine_core_immutable": True,
            },
        )

    def test_source_keys_are_component_specific(self):
        self.assertEqual(source_keys("germ"), ("germ",))
        self.assertEqual(source_keys("oida"), source_keys("core"))
        self.assertIn("oida", source_keys("core"))
        self.assertNotIn("khipu", source_keys("core"))
        self.assertIn("khipu", source_keys("khipu"))
        self.assertIn("oida", source_keys("khipu"))
        self.assertNotIn("germ", source_keys("khipu"))
        self.assertIn("germ", source_keys("full"))
        with self.assertRaises(ValueError):
            source_keys("unknown")

    def test_oida_downloads_use_immutable_model_revisions(self):
        oida_models = [
            model for model in MODELS.values() if model.application == "oida"
        ]
        self.assertTrue(oida_models)
        for model in oida_models:
            self.assertEqual(len(model.download_revision), 40)
            int(model.download_revision, 16)

    def test_live_size_refresh_rejects_boolean_storage_values(self):
        from unittest.mock import patch

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, _limit):
                return b'{"usedStorage": true}'

        model = MODELS["moss-4b-instruct"]
        with patch("listening_stack.catalog.urlopen", return_value=Response()):
            refreshed, warnings = refresh_model_sizes([model])
        self.assertEqual(refreshed, [model])
        self.assertEqual(len(warnings), 1)


if __name__ == "__main__":
    unittest.main()
