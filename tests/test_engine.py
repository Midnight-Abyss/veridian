import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import validate_repo as vr  # noqa: E402

from deus_oculus.engine import (  # noqa: E402
    AI_FIELDS,
    AI_MODES,
    ALLOWED_FIELDS,
    AUDIT_FIELDS,
    REQUIRED_FIELDS,
    RULE_SIGNAL_FIELDS,
    SERVER_DERIVED_ONLY_FIELDS,
    TYPOLOGY_FIELDS,
    canonical_json_hash,
    evaluate_transaction,
)

EXAMPLE = ROOT / "examples" / "decision-envelope.example.json"
CONTRACT = ROOT / "contracts" / "decision-envelope.schema.json"


class EngineTests(unittest.TestCase):
    def load_example(self):
        return json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def test_deterministic_authority_by_default(self):
        env = self.load_example()
        # Server computes det_score from ruleSignals. Set a triggered
        # velocity signal with weight=1.0 to produce score >= 0.85 → block.
        env["ruleSignals"] = [
            {"ruleId": "velocity-24h", "triggered": True, "weight": 1.0},
            {"ruleId": "geo-distance", "triggered": False, "weight": 0.0},
        ]
        env["ai"]["riskScore"] = 0.1

        out = evaluate_transaction(env, ai_enforcement=False)
        self.assertEqual(out["deterministicDecision"], "block")
        self.assertEqual(out["finalDecision"], "block")

    def test_optional_ai_policy_can_raise_to_review(self):
        env = self.load_example()
        # Server computes det_score from ruleSignals. Leave all signals
        # untriggered (weight=0) to produce score < 0.60 → allow.
        env["ruleSignals"] = [
            {"ruleId": "velocity-24h", "triggered": False, "weight": 0.0},
            {"ruleId": "geo-distance", "triggered": False, "weight": 0.0},
        ]
        env["ai"]["riskScore"] = 0.95

        out = evaluate_transaction(env, ai_enforcement=True)
        self.assertEqual(out["deterministicDecision"], "allow")
        self.assertEqual(out["finalDecision"], "review")

    def test_canonical_hash_stable(self):
        payload_a = {"b": 1, "a": 2}
        payload_b = {"a": 2, "b": 1}
        self.assertEqual(canonical_json_hash(payload_a), canonical_json_hash(payload_b))

    def test_repeated_evaluation_is_deterministic_for_same_payload(self):
        env = self.load_example()
        first = evaluate_transaction(env, ai_enforcement=False)
        second = evaluate_transaction(json.loads(json.dumps(env)), ai_enforcement=False)

        self.assertEqual(first, second)

    def test_artifact_hash_matches_canonical_runtime_projection(self):
        env = self.load_example()
        out = evaluate_transaction(env, ai_enforcement=True)
        expected_artifact = {
            "transactionId": env["transactionId"],
            "timestamp": env["timestamp"],
            "deterministicDecision": out["deterministicDecision"],
            "finalDecision": out["finalDecision"],
            "deterministicScore": out["deterministicScore"],
            "aiRiskScore": env["ai"]["riskScore"],
        }

        self.assertEqual(out["audit"]["hashAlgo"], "SHA-256")
        self.assertEqual(
            out["audit"]["artifactHash"], canonical_json_hash({**expected_artifact, "deterministicScore": out["deterministicScore"]})
        )

    def test_validation_rejects_missing_field(self):
        env = self.load_example()
        env.pop("transactionId")
        with self.assertRaisesRegex(ValueError, "missing required field"):
            evaluate_transaction(env)

    def test_validation_rejects_invalid_score(self):
        env = self.load_example()
        env["deterministicScore"] = 1.5
        with self.assertRaisesRegex(ValueError, r"must be in \[0,1\]"):
            evaluate_transaction(env)

    def test_validation_rejects_empty_typologies(self):
        env = self.load_example()
        env["typologies"] = []
        with self.assertRaisesRegex(ValueError, "typologies must be a non-empty array"):
            evaluate_transaction(env)

    def test_validation_rejects_invalid_rule_signal_weight(self):
        env = self.load_example()
        env["ruleSignals"][0]["weight"] = 1.5
        with self.assertRaisesRegex(ValueError, r"ruleSignals\[0\]\.weight must be in \[0,1\]"):
            evaluate_transaction(env)

    def test_validation_rejects_empty_ai_reason(self):
        env = self.load_example()
        env["ai"]["reasons"] = [""]
        with self.assertRaisesRegex(ValueError, r"ai\.reasons\[0\] must be a non-empty string"):
            evaluate_transaction(env)

    def test_validation_rejects_invalid_timestamp_format(self):
        env = self.load_example()
        env["timestamp"] = "not-a-timestamp"
        with self.assertRaisesRegex(ValueError, "timestamp must be a valid RFC 3339 date-time"):
            evaluate_transaction(env)

    def test_validation_rejects_nested_unexpected_typology_field(self):
        env = self.load_example()
        env["typologies"][0]["unexpected"] = True
        with self.assertRaisesRegex(ValueError, r"typologies\[0\] contains unexpected field\(s\): unexpected"):
            evaluate_transaction(env)

    def test_validation_rejects_empty_optional_ai_reasons_array(self):
        env = self.load_example()
        env["ai"]["reasons"] = []
        with self.assertRaisesRegex(ValueError, r"ai\.reasons must be a non-empty array"):
            evaluate_transaction(env)

    def test_validation_rejects_client_supplied_deterministic_decision(self):
        env = self.load_example()
        env["deterministicDecision"] = "review"
        with self.assertRaisesRegex(ValueError, "server-derived output"):
            evaluate_transaction(env)

    def test_engine_contract_constants_match_schema(self):
        contract = vr.load_json(CONTRACT)
        # Schema retains deterministicScore for historical compat;
        # engine no longer accepts it as input. Normalise for comparison.
        schema_required = {f for f in contract["required"] if f != "deterministicScore"}
        schema_props = {f for f in contract["properties"] if f not in ("deterministicScore", "audit")}
        allowed = {f for f in ALLOWED_FIELDS if f not in ("deterministicScore", "audit")}
        self.assertEqual(schema_required, set(REQUIRED_FIELDS))
        self.assertEqual(schema_props, allowed)
        self.assertEqual(set(contract["properties"]["typologies"]["items"]["properties"]), TYPOLOGY_FIELDS)
        self.assertEqual(set(contract["properties"]["ruleSignals"]["items"]["properties"]), RULE_SIGNAL_FIELDS)
        self.assertEqual(set(contract["properties"]["ai"]["properties"]), AI_FIELDS)
        self.assertEqual(set(contract["properties"]["audit"]["properties"]), AUDIT_FIELDS)
        self.assertEqual(set(contract["properties"]["ai"]["properties"]["mode"]["enum"]), AI_MODES)
        self.assertEqual(SERVER_DERIVED_ONLY_FIELDS, {"deterministicDecision"})

    def test_cli_executes(self):
        cmd = [
            "python",
            "-m",
            "deus_oculus.cli",
            str(EXAMPLE),
            "--ai-enforcement",
        ]
        env = os.environ.copy()
        env["PYTHONPATH"] = "src"
        out = subprocess.check_output(cmd, cwd=ROOT, env=env, text=True)
        parsed = json.loads(out)
        self.assertIn("finalDecision", parsed)
        self.assertIn("audit", parsed)


if __name__ == "__main__":
    unittest.main()
