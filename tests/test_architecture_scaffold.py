import unittest

from deus_oculus.architecture import DecisionEnvelope, DecisionOrchestrator


class ArchitectureScaffoldTests(unittest.TestCase):
    def test_orchestrator_smoke(self):
        orchestrator = DecisionOrchestrator()
        result = orchestrator.evaluate(
            DecisionEnvelope(
                transaction_id="tx-arch-0001",
                timestamp="2026-01-01T00:00:00Z",
                deterministic_score=0.9,
                typologies=[{"name": "velocity", "score": 0.9}],
                rule_signals=[{"ruleId": "velocity-24h", "triggered": True}],
            )
        )
        self.assertEqual(result.deterministic_decision, "review")
        self.assertEqual(result.final_decision, "review")
        self.assertTrue(result.audit_hash)


if __name__ == "__main__":
    unittest.main()
