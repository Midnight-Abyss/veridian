"""Tests for the AI advisory service with shadow mode."""

from __future__ import annotations

import pytest

from deus_oculus.architecture.ai_advisory import (
    AIAdvisoryService,
    AIMode,
    AdvisoryOutput,
    FeatureExtractor,
    HeuristicModelBackend,
)
from deus_oculus.architecture.contracts import DecisionEnvelope


def _envelope(
    det_score: float = 0.5,
    typologies: list | None = None,
    rule_signals: list | None = None,
) -> DecisionEnvelope:
    return DecisionEnvelope(
        transaction_id="txn-test-001",
        timestamp="2026-04-08T10:00:00Z",
        deterministic_score=det_score,
        typologies=typologies or [{"name": "baseline", "score": 0.0}],
        rule_signals=rule_signals or [{"ruleId": "baseline", "triggered": False}],
    )


class TestFeatureExtractor:
    def test_basic_extraction(self):
        extractor = FeatureExtractor()
        features = extractor.extract(_envelope(det_score=0.8))
        assert features["deterministic_score"] == 0.8
        assert features["typology_count"] == 1.0
        assert features["rule_signal_count"] == 1.0
        assert features["triggered_rule_count"] == 0.0

    def test_triggered_ratio(self):
        extractor = FeatureExtractor()
        features = extractor.extract(_envelope(
            rule_signals=[
                {"ruleId": "r1", "triggered": True},
                {"ruleId": "r2", "triggered": False},
            ]
        ))
        assert features["triggered_ratio"] == 0.5

    def test_typology_aggregation(self):
        extractor = FeatureExtractor()
        features = extractor.extract(_envelope(
            typologies=[{"name": "a", "score": 0.8}, {"name": "b", "score": 0.4}]
        ))
        assert features["max_typology_score"] == 0.8
        assert features["avg_typology_score"] == pytest.approx(0.6)


class TestHeuristicModelBackend:
    def test_low_score_produces_no_reasons(self):
        backend = HeuristicModelBackend()
        score, reasons = backend.predict({"deterministic_score": 0.1})
        assert score < 0.3
        assert len(reasons) == 0

    def test_high_score_produces_reasons(self):
        backend = HeuristicModelBackend()
        score, reasons = backend.predict({
            "deterministic_score": 0.9,
            "max_typology_score": 0.8,
            "triggered_ratio": 0.6,
            "avg_typology_score": 0.5,
        })
        assert score > 0.5
        assert len(reasons) >= 2

    def test_model_version(self):
        assert HeuristicModelBackend().model_version == "heuristic-v1"


class TestAIAdvisoryService:
    def test_offline_mode_returns_disabled(self):
        service = AIAdvisoryService(mode=AIMode.OFFLINE)
        output = service.score(_envelope())
        assert output.suggested_decision == "none"
        assert "ai_scoring_disabled" in output.reasons
        assert output.mode == AIMode.OFFLINE

    def test_shadow_mode_runs_scoring(self):
        service = AIAdvisoryService(mode=AIMode.SHADOW)
        output = service.score(_envelope(det_score=0.9))
        assert output.risk_score > 0.0
        assert output.mode == AIMode.SHADOW
        assert output.model_version == "heuristic-v1"
        assert output.latency_ms >= 0.0

    def test_advisory_mode(self):
        service = AIAdvisoryService(mode=AIMode.ADVISORY)
        output = service.score(_envelope(det_score=0.5))
        assert output.mode == AIMode.ADVISORY

    def test_gated_influence_high_score(self):
        service = AIAdvisoryService(mode=AIMode.GATED)
        output = service.score(_envelope(
            det_score=0.95,
            typologies=[{"name": "a", "score": 0.9}],
            rule_signals=[{"ruleId": "r1", "triggered": True}],
        ))
        assert service.should_influence_decision(output) is True

    def test_gated_no_influence_low_score(self):
        service = AIAdvisoryService(mode=AIMode.GATED)
        output = service.score(_envelope(det_score=0.2))
        assert service.should_influence_decision(output) is False

    def test_shadow_never_influences(self):
        service = AIAdvisoryService(mode=AIMode.SHADOW)
        output = service.score(_envelope(det_score=0.95))
        assert service.should_influence_decision(output) is False
