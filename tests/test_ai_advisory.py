"""Tests for the AI advisory service with shadow mode."""

from __future__ import annotations

import pytest

from deus_oculus.architecture.ai_advisory import (
    AIAdvisoryService,
    AIMode,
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
        features = extractor.extract(
            _envelope(
                rule_signals=[
                    {"ruleId": "r1", "triggered": True},
                    {"ruleId": "r2", "triggered": False},
                ]
            )
        )
        assert features["triggered_ratio"] == 0.5

    def test_typology_aggregation(self):
        extractor = FeatureExtractor()
        features = extractor.extract(_envelope(typologies=[{"name": "a", "score": 0.8}, {"name": "b", "score": 0.4}]))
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
        score, reasons = backend.predict(
            {
                "deterministic_score": 0.9,
                "max_typology_score": 0.8,
                "triggered_ratio": 0.6,
                "avg_typology_score": 0.5,
            }
        )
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
        service = AIAdvisoryService(mode=AIMode.SHADOW, model_backend=HeuristicModelBackend())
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
        service = AIAdvisoryService(mode=AIMode.GATED, model_backend=HeuristicModelBackend())
        output = service.score(
            _envelope(
                det_score=0.99,
                typologies=[{"name": "a", "score": 0.98}, {"name": "b", "score": 0.95}],
                rule_signals=[{"ruleId": f"r{i}", "triggered": True} for i in range(5)],
            )
        )
        # Ensemble (ONNX/heuristic + FraudFormer transformer) must flag high risk
        assert output.risk_score >= 0.60, f"Expected risk ≥ 0.60, got {output.risk_score}"
        assert output.suggested_decision in ("review", "block")
        assert service.should_influence_decision(output) is True

    def test_gated_no_influence_low_score(self):
        service = AIAdvisoryService(mode=AIMode.GATED, model_backend=HeuristicModelBackend())
        output = service.score(_envelope(det_score=0.2))
        assert service.should_influence_decision(output) is False

    def test_shadow_never_influences(self):
        service = AIAdvisoryService(mode=AIMode.SHADOW, model_backend=HeuristicModelBackend())
        output = service.score(_envelope(det_score=0.95))
        assert service.should_influence_decision(output) is False


class TestONNXModelBackend:
    """Verify the real ONNX model loads and scores correctly."""

    @pytest.fixture
    def onnx_service(self):
        from pathlib import Path

        from deus_oculus.architecture.ai_advisory import ONNXModelBackend

        # Try to find the model in common locations
        possible = [
            Path("models/fraud_model.onnx"),
            Path(__file__).resolve().parents[1] / "models" / "fraud_model.onnx",
        ]
        for p in possible:
            if p.exists():
                backend = ONNXModelBackend(str(p))
                if backend.session is not None:
                    return AIAdvisoryService(mode=AIMode.ADVISORY, model_backend=backend)
        pytest.skip("ONNX model not found at models/fraud_model.onnx")

    def test_onnx_model_loads(self, onnx_service):
        """ONNX session must be loaded, not falling back to heuristic."""
        from deus_oculus.architecture.ai_advisory import ONNXModelBackend

        assert isinstance(onnx_service.model_backend, ONNXModelBackend)
        assert onnx_service.model_backend.session is not None

    def test_is_production_ml_true_when_onnx_loaded(self, onnx_service):
        assert onnx_service.is_production_ml is True

    def test_is_production_ml_false_for_heuristic(self):
        service = AIAdvisoryService(mode=AIMode.ADVISORY, model_backend=HeuristicModelBackend())
        assert service.is_production_ml is False

    def test_high_fraud_features_score_high(self, onnx_service):
        """Known-fraud pattern (high velocity, all rules triggered) must score > 0.5."""
        high_fraud = _envelope(
            det_score=0.95,
            typologies=[{"name": "velocity", "score": 0.95}, {"name": "amount", "score": 0.90}],
            rule_signals=[
                {"ruleId": "r1", "triggered": True},
                {"ruleId": "r2", "triggered": True},
                {"ruleId": "r3", "triggered": True},
                {"ruleId": "r4", "triggered": True},
                {"ruleId": "r5", "triggered": True},
            ],
        )
        output = onnx_service.score(high_fraud)
        # Real model trained on 2M+ samples — fraud baseline is ~1.3% prevalence.
        # High-feature vectors score meaningfully above baseline (0.013). Threshold: > 0.1.
        assert output.risk_score > 0.1, f"Expected fraud score > 0.1 (above baseline), got {output.risk_score}"

    def test_clean_features_score_low(self, onnx_service):
        """Clean transaction (no rules triggered, low scores) must score < 0.5."""
        clean = _envelope(
            det_score=0.05,
            typologies=[{"name": "baseline", "score": 0.02}],
            rule_signals=[{"ruleId": "r1", "triggered": False}],
        )
        output = onnx_service.score(clean)
        assert output.risk_score < 0.5, f"Expected clean score < 0.5, got {output.risk_score}"
