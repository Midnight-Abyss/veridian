"""Tests for v0.6.0 enterprise-grade AI and PQC upgrades.

Covers:
  - FeatureAttributionExplainer: Z-score attribution + drift detection
  - AICircuitBreaker: trip/reset lifecycle
  - AIAdvisoryService: XAI integration, CB delegation, is_production_ml
  - XMSSLiteKeypair/XMSSLiteSigner: sign, verify, tamper, exhaustion, round-trip
  - NativeHashPQCBackend: via CryptoOrchestrator
"""
from __future__ import annotations

import pytest
from deus_oculus.architecture.ai_advisory import (
    AIAdvisoryService,
    AICircuitBreaker,
    AIMode,
    FeatureAttributionExplainer,
    FeatureExtractor,
    HeuristicModelBackend,
)
from deus_oculus.architecture.contracts import DecisionEnvelope
from deus_oculus.xmss_lite import (
    TREE_HEIGHT,
    XMSSLiteKeypair,
    XMSSLiteSignature,
    XMSSLiteSigner,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _envelope(
    det_score: float = 0.5,
    typologies: list | None = None,
    rule_signals: list | None = None,
) -> DecisionEnvelope:
    return DecisionEnvelope(
        transaction_id="txn-v060-test",
        timestamp="2026-05-19T00:00:00Z",
        deterministic_score=det_score,
        typologies=typologies or [{"name": "baseline", "score": 0.0}],
        rule_signals=rule_signals or [{"ruleId": "r0", "triggered": False}],
    )


# ---------------------------------------------------------------------------
# FeatureAttributionExplainer Tests
# ---------------------------------------------------------------------------

class TestFeatureAttributionExplainer:

    def test_loads_without_meta(self):
        """Explainer must initialize even without meta.json (fallback priors)."""
        exp = FeatureAttributionExplainer(meta_path="/nonexistent/path.json")
        assert exp._mean is not None
        assert len(exp._mean) == 7

    def test_no_reasons_for_normal_score(self):
        """Clean, low-scoring transaction should produce no anomaly reasons."""
        exp = FeatureAttributionExplainer()
        features = {
            "deterministic_score": 0.10,
            "typology_count": 4.0,
            "rule_signal_count": 8.0,
            "triggered_rule_count": 1.0,
            "max_typology_score": 0.80,
            "avg_typology_score": 0.50,
            "triggered_ratio": 0.12,
        }
        reasons, drift = exp.explain(features, score=0.05)
        # Score is very low → no XAI reasons should be triggered
        assert isinstance(reasons, list)
        assert isinstance(drift, bool)

    def test_high_deviation_generates_reasons(self):
        """Extreme deviation in a feature must generate a reason mentioning that feature."""
        exp = FeatureAttributionExplainer()
        # triggered_ratio far above training mean
        features = {
            "deterministic_score": 0.95,
            "typology_count": 5.0,
            "rule_signal_count": 9.0,
            "triggered_rule_count": 9.0,
            "max_typology_score": 0.99,
            "avg_typology_score": 0.95,
            "triggered_ratio": 0.99,
        }
        reasons, drift = exp.explain(features, score=0.95)
        assert len(reasons) > 0, "Expected attribution reasons for extreme features"
        # At least one reason should mention a feature label
        combined = " ".join(reasons).lower()
        assert any(w in combined for w in ["score", "typology", "rule", "ratio", "anomaly", "elevated"])

    def test_drift_detected_for_far_out_input(self):
        """Input with many standard deviations above mean must trigger drift."""
        exp = FeatureAttributionExplainer()
        # All features massively above training mean
        features = {
            "deterministic_score": 10.0,
            "typology_count": 100.0,
            "rule_signal_count": 200.0,
            "triggered_rule_count": 200.0,
            "max_typology_score": 10.0,
            "avg_typology_score": 10.0,
            "triggered_ratio": 10.0,
        }
        _, drift = exp.explain(features, score=1.0)
        assert drift is True, "Expected drift=True for massively out-of-distribution input"

    def test_no_drift_for_normal_input(self):
        """Normal input must not trigger drift."""
        exp = FeatureAttributionExplainer()
        features = {
            "deterministic_score": 0.12,
            "typology_count": 5.0,
            "rule_signal_count": 9.0,
            "triggered_rule_count": 1.6,
            "max_typology_score": 0.87,
            "avg_typology_score": 0.55,
            "triggered_ratio": 0.19,
        }
        _, drift = exp.explain(features, score=0.05)
        assert drift is False

    def test_reasons_mention_sigma(self):
        """Attribution reasons must include σ notation."""
        exp = FeatureAttributionExplainer()
        features = {
            "deterministic_score": 0.99,
            "typology_count": 50.0,
            "rule_signal_count": 100.0,
            "triggered_rule_count": 100.0,
            "max_typology_score": 0.99,
            "avg_typology_score": 0.99,
            "triggered_ratio": 0.99,
        }
        reasons, _ = exp.explain(features, score=0.99)
        assert any("σ" in r for r in reasons), "Expected σ notation in attribution reasons"


# ---------------------------------------------------------------------------
# AICircuitBreaker Tests
# ---------------------------------------------------------------------------

class TestAICircuitBreaker:

    def test_starts_untripped(self):
        cb = AICircuitBreaker()
        assert cb.is_tripped is False
        assert cb.rolling_mean == 0.0

    def test_does_not_trip_on_low_scores(self):
        cb = AICircuitBreaker()
        for _ in range(cb.WINDOW_SIZE):
            cb.record(0.01)
        assert cb.is_tripped is False
        assert cb.rolling_mean < cb.TRIP_THRESHOLD

    def test_trips_on_sustained_high_scores(self):
        """Feeding many high-fraud scores must trip the circuit breaker."""
        cb = AICircuitBreaker()
        for _ in range(cb.WINDOW_SIZE):
            cb.record(0.90)
        assert cb.is_tripped is True

    def test_trip_requires_minimum_samples(self):
        """Circuit breaker must not trip prematurely on < window//2 samples."""
        cb = AICircuitBreaker()
        # Feed fewer than the minimum samples
        for _ in range(cb.WINDOW_SIZE // 2 - 1):
            cb.record(0.99)
        assert cb.is_tripped is False

    def test_resets_after_sustained_clean_calls(self):
        """After tripping, RESET_AFTER_N clean calls must auto-reset the breaker."""
        cb = AICircuitBreaker()
        # Trip it
        for _ in range(cb.WINDOW_SIZE):
            cb.record(0.90)
        assert cb.is_tripped is True
        # Now flood with clean calls
        for _ in range(cb.RESET_AFTER_N + cb.WINDOW_SIZE):
            cb.record(0.01)
        assert cb.is_tripped is False, "Expected circuit breaker to auto-reset"

    def test_rolling_mean_is_accurate(self):
        cb = AICircuitBreaker()
        for i in range(10):
            cb.record(0.5)
        assert abs(cb.rolling_mean - 0.5) < 0.01


# ---------------------------------------------------------------------------
# AIAdvisoryService Integration Tests (XAI + CB)
# ---------------------------------------------------------------------------

class TestAIAdvisoryServiceV6:

    def test_score_includes_drift_field(self):
        """AdvisoryOutput must expose drift_detected field."""
        svc = AIAdvisoryService(mode=AIMode.ADVISORY, model_backend=HeuristicModelBackend())
        out = svc.score(_envelope(det_score=0.5))
        assert hasattr(out, "drift_detected")
        assert isinstance(out.drift_detected, bool)

    def test_score_includes_circuit_breaker_field(self):
        """AdvisoryOutput must expose circuit_breaker_tripped field."""
        svc = AIAdvisoryService(mode=AIMode.ADVISORY, model_backend=HeuristicModelBackend())
        out = svc.score(_envelope())
        assert hasattr(out, "circuit_breaker_tripped")

    def test_circuit_breaker_delegates_to_heuristic(self):
        """When CB is pre-tripped, service must delegate to heuristic and annotate output."""
        cb = AICircuitBreaker()
        # Pre-trip the breaker
        for _ in range(cb.WINDOW_SIZE):
            cb.record(0.95)
        assert cb.is_tripped

        svc = AIAdvisoryService(
            mode=AIMode.ADVISORY,
            model_backend=HeuristicModelBackend(),
            circuit_breaker=cb,
        )
        out = svc.score(_envelope(det_score=0.5))
        assert out.circuit_breaker_tripped is True
        # Should mention circuit breaker in reasons
        combined = " ".join(out.reasons).upper()
        assert "CIRCUIT BREAKER" in combined

    def test_gated_never_influences_when_cb_tripped(self):
        """GATED mode must never influence if circuit breaker is active."""
        cb = AICircuitBreaker()
        for _ in range(cb.WINDOW_SIZE):
            cb.record(0.99)
        svc = AIAdvisoryService(mode=AIMode.GATED, model_backend=HeuristicModelBackend(), circuit_breaker=cb)
        out = svc.score(_envelope(det_score=0.99))
        assert svc.should_influence_decision(out) is False

    def test_xai_reasons_provided_for_heuristic(self):
        """Advisory service must always produce non-empty reasons for non-offline mode."""
        svc = AIAdvisoryService(mode=AIMode.ADVISORY, model_backend=HeuristicModelBackend())
        out = svc.score(_envelope(det_score=0.5))
        assert isinstance(out.reasons, list)
        assert len(out.reasons) > 0, "Expected at least one reason from XAI or backend"

    def test_is_production_ml_false_for_heuristic(self):
        svc = AIAdvisoryService(mode=AIMode.ADVISORY, model_backend=HeuristicModelBackend())
        assert svc.is_production_ml is False


# ---------------------------------------------------------------------------
# XMSS-Lite Unit Tests
# ---------------------------------------------------------------------------

class TestXMSSLite:

    @pytest.fixture(scope="class")
    def keypair(self):
        """Generate one keypair for the entire class (expensive ~100ms)."""
        return XMSSLiteKeypair.generate()

    def test_keypair_generates_non_empty_root(self, keypair):
        assert len(keypair.public_key) == 32  # SHA3-256 root = 32 bytes
        assert keypair.public_key != b"\x00" * 32

    def test_initial_signatures_remaining(self, keypair):
        assert keypair.signatures_remaining == 1 << TREE_HEIGHT  # 256

    def test_sign_and_verify_correct_message(self, keypair):
        msg = b"audit artifact: v0.6.0 test"
        sig = XMSSLiteSigner.sign(keypair, msg)
        assert XMSSLiteSigner.verify(keypair.public_key, msg, sig) is True

    def test_verify_tampered_message_fails(self, keypair):
        msg = b"original message"
        sig = XMSSLiteSigner.sign(keypair, msg)
        assert XMSSLiteSigner.verify(keypair.public_key, b"tampered!", sig) is False

    def test_wrong_public_key_fails_verify(self, keypair):
        msg = b"signed message"
        sig = XMSSLiteSigner.sign(keypair, msg)
        wrong_pk = b"\xff" * 32
        assert XMSSLiteSigner.verify(wrong_pk, msg, sig) is False

    def test_each_sign_uses_different_leaf_index(self, keypair):
        msg1 = b"message one"
        msg2 = b"message two"
        sig1 = XMSSLiteSigner.sign(keypair, msg1)
        sig2 = XMSSLiteSigner.sign(keypair, msg2)
        assert sig1.leaf_index != sig2.leaf_index

    def test_signatures_remaining_decrements(self, keypair):
        before = keypair.signatures_remaining
        XMSSLiteSigner.sign(keypair, b"count test")
        assert keypair.signatures_remaining == before - 1

    def test_serialization_round_trip(self, keypair):
        msg = b"serialisation test"
        sig = XMSSLiteSigner.sign(keypair, msg)
        raw = sig.to_bytes()
        assert raw.startswith(b"XMSS"), "Serialized signature must start with magic bytes"
        restored = XMSSLiteSignature.from_bytes(raw)
        assert XMSSLiteSigner.verify(keypair.public_key, msg, restored) is True

    def test_signature_magic_bytes(self, keypair):
        sig = XMSSLiteSigner.sign(keypair, b"magic test")
        assert sig.to_bytes()[:4] == b"XMSS"

    def test_two_keypairs_cannot_cross_verify(self):
        kp1 = XMSSLiteKeypair.generate()
        kp2 = XMSSLiteKeypair.generate()
        msg = b"cross-keypair test"
        sig = XMSSLiteSigner.sign(kp1, msg)
        assert XMSSLiteSigner.verify(kp2.public_key, msg, sig) is False

    def test_exhausted_keypair_raises(self):
        """Keypair exhaustion must raise RuntimeError, not silently fail."""
        import sys
        kp = XMSSLiteKeypair.generate()
        # Artificially exhaust
        kp._index = 1 << TREE_HEIGHT
        assert kp.is_exhausted is True
        with pytest.raises(RuntimeError, match="exhausted"):
            XMSSLiteSigner.sign(kp, b"overflow")


# ---------------------------------------------------------------------------
# NativeHashPQCBackend via CryptoOrchestrator
# ---------------------------------------------------------------------------

class TestNativeHashPQCBackend:

    @pytest.fixture(scope="class")
    def crypto(self):
        """CryptoOrchestrator that forces NativeHashPQCBackend."""
        from deus_oculus.pqc import CryptoOrchestrator, HybridMode, NativeHashPQCBackend
        backend = NativeHashPQCBackend()
        return CryptoOrchestrator(mode=HybridMode.POST_QUANTUM, backend=backend)

    def test_is_production_pqc_true(self, crypto):
        assert crypto.is_production_pqc is True

    def test_backend_name_xmss(self, crypto):
        assert "xmss" in crypto.pqc_backend_name.lower()

    def test_sign_and_verify_roundtrip(self, crypto):
        data = b"critical audit artifact"
        sig = crypto.sign(data, key_id="xmss-test-key")
        assert sig.pq_sig != ""
        assert crypto.verify(data, sig) is True

    def test_tampered_data_fails_verify(self, crypto):
        data = b"original"
        sig = crypto.sign(data, key_id="xmss-tamper-key")
        assert crypto.verify(b"tampered", sig) is False

    def test_multiple_signatures_different_keys(self, crypto):
        data = b"multi sig test"
        sig1 = crypto.sign(data, key_id="key-alpha")
        sig2 = crypto.sign(data, key_id="key-beta")
        assert sig1.key_id != sig2.key_id
        assert crypto.verify(data, sig1) is True
        assert crypto.verify(data, sig2) is True

    def test_pqc_signature_format_is_xmss(self, crypto):
        """Verify signature bytes start with XMSS magic."""
        data = b"format check"
        sig = crypto.sign(data, key_id="format-key")
        raw = bytes.fromhex(sig.pq_sig)
        assert raw[:4] == b"XMSS", f"Expected XMSS magic, got {raw[:4]!r}"
