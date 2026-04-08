import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import validate_repo as vr  # noqa: E402

from deus_oculus import api as api_module  # noqa: E402


class ValidateRepoSchemaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = vr.load_json(ROOT / "contracts" / "decision-envelope.schema.json")
        self.example = vr.load_json(ROOT / "examples" / "decision-envelope.example.json")
        self.openapi = vr.load_json(ROOT / "docs" / "api" / "openapi.json")

    def test_example_matches_schema(self):
        vr.validate_against_schema(self.schema, self.example)

    def test_rejects_additional_property(self):
        self.example["unexpected"] = "x"
        with self.assertRaises(vr.SchemaValidationError):
            vr.validate_against_schema(self.schema, self.example)

    def test_openapi_request_schema_matches_contract(self):
        vr.validate_openapi_contract_alignment(self.schema, self.openapi)

    def test_openapi_runtime_contract_matches_documented_behavior(self):
        vr.validate_openapi_runtime_contract_alignment(self.openapi)

    def test_engine_contract_matches_schema(self):
        vr.validate_engine_contract_alignment(self.schema)

    def test_example_payload_matches_canonical_request_contract_everywhere(self):
        vr.validate_example_payload_consistency(self.schema, self.openapi, self.example)

    def test_request_runtime_acceptance_matches_schema_and_openapi(self):
        vr.validate_request_runtime_acceptance_alignment(self.schema, self.openapi, self.example)

    def test_auth_configuration_safety_checks_pass_for_current_spec(self):
        vr.validate_auth_runtime_policy_alignment()
        vr.validate_auth_configuration_safety(self.openapi)

    def test_auth_configuration_rejects_authorization_header_reuse(self):
        broken = json.loads(json.dumps(self.openapi))
        broken["components"]["securitySchemes"]["legacyApiKey"]["name"] = "Authorization"
        with self.assertRaisesRegex(vr.SchemaValidationError, "must not reuse Authorization"):
            vr.validate_auth_configuration_safety(broken)


    def test_request_runtime_acceptance_matrix_includes_new_invalid_baselines(self):
        scenarios = vr.invalid_request_scenarios(self.example)

        self.assertIn("additional_top_level_field", scenarios)
        self.assertIn("empty_ai_reason", scenarios)
        self.assertEqual(scenarios["additional_top_level_field"]["unexpected"], "drift")
        self.assertEqual(scenarios["empty_ai_reason"]["ai"]["reasons"], [""])

    def test_duplicate_submission_baseline_passes_for_current_repository(self):
        vr.validate_duplicate_submission_baseline(self.example)

    def test_duplicate_submission_baseline_detects_missing_conflict(self):
        original_repo = vr.api_module.SQLiteDecisionRepository

        class NoConflictRepository:
            def __init__(self, db_path: str) -> None:
                self.saved = None

            def save_decision(self, tenant_id, transaction_id, request_payload, response_payload):
                self.saved = response_payload

            def get_by_transaction_id(self, tenant_id, transaction_id):
                return self.saved

            def list_recent_audit(self, tenant_id, limit=50):
                return [{"event_type": "decision.saved"}]

        try:
            vr.api_module.SQLiteDecisionRepository = NoConflictRepository
            with self.assertRaisesRegex(vr.SchemaValidationError, "no longer raises RepositoryConflictError"):
                vr.validate_duplicate_submission_baseline(self.example)
        finally:
            vr.api_module.SQLiteDecisionRepository = original_repo

    def test_batch_schema_requires_non_empty_items_and_no_extra_properties(self):
        batch_schema = self.openapi["paths"]["/v1/decisions/batch"]["post"]["requestBody"]["content"]["application/json"]["schema"]
        self.assertEqual(batch_schema["required"], ["items"])
        self.assertIs(batch_schema["additionalProperties"], False)
        self.assertEqual(batch_schema["properties"]["items"]["minItems"], 1)
        self.assertEqual(batch_schema["properties"]["items"]["maxItems"], api_module.ServiceConfig.max_batch_items)

    def test_openapi_runtime_alignment_rejects_missing_rate_limit_response(self):
        broken = json.loads(json.dumps(self.openapi))
        del broken["paths"]["/v1/decisions/recent"]["get"]["responses"]["429"]
        with self.assertRaisesRegex(vr.SchemaValidationError, "missing runtime response code\\(s\\): 429"):
            vr.validate_openapi_runtime_contract_alignment(broken)

    def test_openapi_runtime_alignment_rejects_missing_required_query_parameter(self):
        broken = json.loads(json.dumps(self.openapi))
        broken["paths"]["/v1/decisions"]["get"]["parameters"] = [
            parameter
            for parameter in broken["paths"]["/v1/decisions"]["get"]["parameters"]
            if parameter["name"] != "transactionId"
        ]
        with self.assertRaisesRegex(vr.SchemaValidationError, "missing query parameter 'transactionId'"):
            vr.validate_openapi_runtime_contract_alignment(broken)


class ValidateRepoConflictMarkerTests(unittest.TestCase):
    def test_conflict_marker_detection_helper(self):
        marker_text = "<" * 7 + " HEAD\nfoo\n" + "=" * 7 + "\nbar\n" + ">" * 7 + " main\n"
        self.assertTrue(vr._contains_merge_conflict_markers(marker_text))
        self.assertFalse(vr._contains_merge_conflict_markers("normal content"))

    def test_validate_no_merge_conflict_markers_fails_when_marker_present(self):
        with tempfile.TemporaryDirectory() as td:
            old_root = vr.ROOT
            try:
                vr.ROOT = Path(td)
                (Path(td) / "README.md").write_text("ok\n", encoding="utf-8")
                bad = "<" * 7 + " HEAD\nconflict\n" + "=" * 7 + "\nother\n" + ">" * 7 + " branch\n"
                (Path(td) / "bad.yml").write_text(bad, encoding="utf-8")
                with self.assertRaises(SystemExit):
                    vr.validate_no_merge_conflict_markers()
            finally:
                vr.ROOT = old_root


if __name__ == "__main__":
    unittest.main()
