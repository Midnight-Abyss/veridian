import json
import tempfile
import unittest
from pathlib import Path

from scripts.replay_golden_vectors import GoldenVectorError, _load_vectors, replay_vectors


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
    def test_load_vectors_rejects_missing_file(self):
        with self.assertRaises(GoldenVectorError):
            _load_vectors(Path("tests/golden/does-not-exist.json"))

    def test_load_vectors_rejects_invalid_json(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.json"
            p.write_text("not-json", encoding="utf-8")
            with self.assertRaises(GoldenVectorError):
                _load_vectors(p)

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


    def test_replay_vectors_rejects_duplicate_vector_names(self):
        vectors = json.loads(Path("tests/golden/decision_replay_vectors.json").read_text(encoding="utf-8"))
        vectors[1]["name"] = vectors[0]["name"]
        with self.assertRaises(GoldenVectorError):
            replay_vectors(vectors)

    def test_replay_vectors_rejects_non_boolean_ai_enforcement(self):
        vectors = json.loads(Path("tests/golden/decision_replay_vectors.json").read_text(encoding="utf-8"))
        vectors[0]["ai_enforcement"] = "true"
        with self.assertRaises(GoldenVectorError):
            replay_vectors(vectors)


if __name__ == "__main__":
    unittest.main()
