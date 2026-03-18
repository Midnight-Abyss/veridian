import json
import unittest
from pathlib import Path

from scripts.replay_golden_vectors import GoldenVectorError, replay_vectors


class GoldenReplayTests(unittest.TestCase):
    def test_replay_vectors_passes_for_repository_golden_set(self):
        vectors = json.loads(Path("tests/golden/decision_replay_vectors.json").read_text(encoding="utf-8"))
        self.assertEqual(replay_vectors(vectors), [])

    def test_replay_vectors_reports_mismatch(self):
        vectors = json.loads(Path("tests/golden/decision_replay_vectors.json").read_text(encoding="utf-8"))
        vectors[0]["expected"]["finalDecision"] = "allow"
        failures = replay_vectors(vectors)
        self.assertTrue(any("finalDecision" in f for f in failures))


class GoldenReplayValidationTests(unittest.TestCase):
    def test_replay_vectors_rejects_missing_expected_fields(self):
        bad_vectors = [
            {
                "name": "bad-vector",
                "input": {
                    "transactionId": "tx-1",
                    "timestamp": "2026-01-01T00:00:00Z",
                    "deterministicScore": 0.7,
                    "typologies": [],
                    "ruleSignals": [],
                },
                "expected": {"finalDecision": "review"},
            }
        ]
        with self.assertRaises(GoldenVectorError):
            replay_vectors(bad_vectors)

    def test_replay_vectors_rejects_non_boolean_ai_enforcement(self):
        vectors = json.loads(Path("tests/golden/decision_replay_vectors.json").read_text(encoding="utf-8"))
        vectors[0]["ai_enforcement"] = "true"
        with self.assertRaises(GoldenVectorError):
            replay_vectors(vectors)


if __name__ == "__main__":
    unittest.main()
