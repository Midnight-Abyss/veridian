"""Tests for the rule engine framework.

Covers individual rules, typology aggregation, and the composite RuleEngine.
"""

from __future__ import annotations

import pytest

from deus_oculus.rules import (
    AmountThresholdRule,
    GeographicAnomalyRule,
    IdentityMismatchRule,
    RuleEngine,
    RuleSignal,
    TimePatternRule,
    TypologyAggregator,
    VelocityRule,
)

# ------------------------------------------------------------------ helpers

def _envelope(
    det_score: float = 0.5,
    typologies: list | None = None,
    rule_signals: list | None = None,
) -> dict:
    return {
        "transactionId": "txn-test-001",
        "timestamp": "2026-04-08T10:00:00Z",
        "deterministicScore": det_score,
        "typologies": typologies if typologies is not None else [{"name": "baseline", "score": 0.0}],
        "ruleSignals": rule_signals if rule_signals is not None else [{"ruleId": "baseline", "triggered": False}],
    }


# ------------------------------------------------------------------ VelocityRule

class TestVelocityRule:
    def test_not_triggered_when_absent(self):
        rule = VelocityRule()
        sig = rule.evaluate(_envelope())
        assert sig.rule_id == "velocity-24h"
        assert sig.triggered is False
        assert sig.weight == 0.0

    def test_triggered_by_signal(self):
        sig = VelocityRule().evaluate(_envelope(
            rule_signals=[{"ruleId": "velocity-24h", "triggered": True, "weight": 1.5}]
        ))
        assert sig.triggered is True
        assert sig.weight == 1.5
        assert "velocity" in sig.reason.lower()

    def test_not_triggered_explicitly(self):
        sig = VelocityRule().evaluate(_envelope(
            rule_signals=[{"ruleId": "velocity-24h", "triggered": False}]
        ))
        assert sig.triggered is False


# ------------------------------------------------------------------ AmountThresholdRule

class TestAmountThresholdRule:
    def test_below_threshold(self):
        sig = AmountThresholdRule().evaluate(_envelope(det_score=0.5))
        assert sig.triggered is False
        assert sig.weight == 0.0

    def test_at_threshold(self):
        sig = AmountThresholdRule().evaluate(_envelope(det_score=0.75))
        assert sig.triggered is True
        assert sig.weight == 0.8

    def test_above_threshold(self):
        sig = AmountThresholdRule().evaluate(_envelope(det_score=0.95))
        assert sig.triggered is True
        assert "amount" in sig.reason.lower()


# ------------------------------------------------------------------ GeographicAnomalyRule

class TestGeographicAnomalyRule:
    def test_no_typologies(self):
        sig = GeographicAnomalyRule().evaluate(_envelope())
        assert sig.triggered is False

    def test_triggered_by_geo_typology(self):
        sig = GeographicAnomalyRule().evaluate(_envelope(
            typologies=[{"name": "geographic", "score": 0.8}]
        ))
        assert sig.triggered is True
        assert "geographic" in sig.reason.lower()

    def test_below_threshold(self):
        sig = GeographicAnomalyRule().evaluate(_envelope(
            typologies=[{"name": "geographic", "score": 0.3}]
        ))
        assert sig.triggered is False


# ------------------------------------------------------------------ TimePatternRule

class TestTimePatternRule:
    def test_no_typologies(self):
        assert TimePatternRule().evaluate(_envelope()).triggered is False

    def test_triggered(self):
        sig = TimePatternRule().evaluate(_envelope(
            typologies=[{"name": "time-pattern", "score": 0.9}]
        ))
        assert sig.triggered is True

    def test_below_threshold(self):
        sig = TimePatternRule().evaluate(_envelope(
            typologies=[{"name": "temporal", "score": 0.5}]
        ))
        assert sig.triggered is False


# ------------------------------------------------------------------ IdentityMismatchRule

class TestIdentityMismatchRule:
    def test_no_signals(self):
        assert IdentityMismatchRule().evaluate(_envelope()).triggered is False

    def test_triggered(self):
        sig = IdentityMismatchRule().evaluate(_envelope(
            rule_signals=[{"ruleId": "identity-mismatch", "triggered": True, "weight": 0.9}]
        ))
        assert sig.triggered is True
        assert sig.weight == 0.9


# ------------------------------------------------------------------ TypologyAggregator

class TestTypologyAggregator:
    def test_all_untriggered(self):
        signals = [
            RuleSignal(rule_id="velocity-24h", triggered=False, weight=0.0),
            RuleSignal(rule_id="amount-anomaly", triggered=False, weight=0.0),
        ]
        agg = TypologyAggregator()
        scores = agg.aggregate(signals)
        assert all(ts.score == 0.0 for ts in scores)

    def test_partial_trigger(self):
        signals = [
            RuleSignal(rule_id="velocity-24h", triggered=True, weight=1.0, reason="fast"),
            RuleSignal(rule_id="time-pattern", triggered=False, weight=0.5),
        ]
        agg = TypologyAggregator()
        scores = agg.aggregate(signals)
        velocity_ts = next(ts for ts in scores if ts.name == "velocity")
        # weight=1.0 triggered / total_weight=1.5 = 0.6667
        assert velocity_ts.score == pytest.approx(0.6667, abs=0.001)
        assert "velocity-24h" in velocity_ts.triggered_rules

    def test_full_trigger(self):
        signals = [
            RuleSignal(rule_id="velocity-24h", triggered=True, weight=1.0),
            RuleSignal(rule_id="time-pattern", triggered=True, weight=0.5),
        ]
        agg = TypologyAggregator()
        scores = agg.aggregate(signals)
        velocity_ts = next(ts for ts in scores if ts.name == "velocity")
        assert velocity_ts.score == 1.0


# ------------------------------------------------------------------ RuleEngine

class TestRuleEngine:
    def test_clean_envelope_low_score(self):
        """Clean envelope → no rules triggered, low composite."""
        engine = RuleEngine()
        result = engine.evaluate(_envelope(det_score=0.1))
        assert result.composite_score < 0.3
        assert result.triggered_rules == []
        assert result.reasons == []

    def test_high_score_triggers_amount_rule(self):
        """High deterministicScore triggers the amount-anomaly rule."""
        engine = RuleEngine()
        result = engine.evaluate(_envelope(det_score=0.9))
        assert "amount-anomaly" in result.triggered_rules
        assert result.composite_score > 0.4

    def test_multiple_rule_triggers(self):
        """Multiple signals → multiple triggered rules."""
        env = _envelope(
            det_score=0.85,
            typologies=[{"name": "geographic", "score": 0.9}],
            rule_signals=[
                {"ruleId": "velocity-24h", "triggered": True, "weight": 1.0},
                {"ruleId": "identity-mismatch", "triggered": True, "weight": 0.9},
            ],
        )
        engine = RuleEngine()
        result = engine.evaluate(env)
        assert len(result.triggered_rules) >= 3
        assert result.composite_score > 0.5

    def test_typology_scores_present(self):
        engine = RuleEngine()
        result = engine.evaluate(_envelope())
        typo_names = {ts.name for ts in result.typology_scores}
        assert "velocity" in typo_names
        assert "amount-anomaly" in typo_names
        assert "geographic" in typo_names
        assert "identity" in typo_names


# ------------------------------------------------------------------ evaluate_with_rules integration

class TestEvaluateWithRulesIntegration:
    """Verify that evaluate_with_rules produces the expected response shape."""

    def test_response_contains_rule_analysis(self):
        from deus_oculus.engine import evaluate_with_rules

        env = _envelope(det_score=0.5)
        result = evaluate_with_rules(env)
        assert "deterministicDecision" in result
        assert "finalDecision" in result
        assert "audit" in result
        assert "ruleAnalysis" in result

        ra = result["ruleAnalysis"]
        assert "compositeScore" in ra
        assert "triggeredRules" in ra
        assert "reasons" in ra
        assert "typologyScores" in ra
        assert isinstance(ra["typologyScores"], list)

    def test_high_score_produces_block(self):
        from deus_oculus.engine import evaluate_with_rules

        env = _envelope(
            det_score=0.95,
            rule_signals=[
                {"ruleId": "velocity-24h", "triggered": True, "weight": 0.6},
                {"ruleId": "identity-mismatch", "triggered": True, "weight": 0.9},
            ],
        )
        result = evaluate_with_rules(env)
        assert result["deterministicDecision"] == "block"
        assert result["ruleAnalysis"]["compositeScore"] > 0.0
