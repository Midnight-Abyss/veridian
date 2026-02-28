import sys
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


if __name__ == "__main__":
    unittest.main()
