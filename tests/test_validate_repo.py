import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import validate_repo as vr  # noqa: E402


class ValidateRepoSchemaTests(unittest.TestCase):
    def test_example_matches_schema(self):
        schema = vr.load_json(ROOT / "contracts" / "decision-envelope.schema.json")
        example = vr.load_json(ROOT / "examples" / "decision-envelope.example.json")
        vr.validate_against_schema(schema, example)

    def test_rejects_additional_property(self):
        schema = vr.load_json(ROOT / "contracts" / "decision-envelope.schema.json")
        example = vr.load_json(ROOT / "examples" / "decision-envelope.example.json")
        example["unexpected"] = "x"
        with self.assertRaises(vr.SchemaValidationError):
            vr.validate_against_schema(schema, example)

    def test_openapi_request_schema_matches_contract(self):
        contract = vr.load_json(ROOT / "contracts" / "decision-envelope.schema.json")
        expected_request_schema = {
            key: value for key, value in contract.items() if key not in {"$schema", "$id", "title"}
        }
        openapi = vr.load_json(ROOT / "docs" / "api" / "openapi.json")
        request_schema = openapi["paths"]["/v1/decisions"]["post"]["requestBody"]["content"]["application/json"]["schema"]
        batch_item_schema = openapi["paths"]["/v1/decisions/batch"]["post"]["requestBody"]["content"]["application/json"]["schema"]["properties"]["items"]["items"]
        self.assertEqual(request_schema, expected_request_schema)
        self.assertEqual(batch_item_schema, expected_request_schema)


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
