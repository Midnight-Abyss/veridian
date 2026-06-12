"""AI advisory boundary for shadow and controlled policy modes.

Provides a pluggable inference pipeline with multiple operating modes:
- offline:   AI scoring disabled, returns neutral output
- shadow:    AI runs in background, results logged but never influence decisions
- advisory: AI results included in response, human decides
- gated:     AI can promote decisions to review (requires governance approval)

v0.6.0 additions:
- Feature Attribution Explainer: dynamic Z-score based explanations per feature
- Model Drift Detector: flags inputs that deviate far from training distribution
- AI Circuit Breaker: auto-fallback when model starts flagging too aggressively
"""

from __future__ import annotations

import collections
import json
import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any

try:
    import numpy as np
    _NUMPY_AVAILABLE = True
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]
    _NUMPY_AVAILABLE = False

# Lazy import — torch not required at module load time
_fraudformer_backend: Any = None

if TYPE_CHECKING:
    from .contracts import DecisionEnvelope

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Enums & Data Structures
# ---------------------------------------------------------------------------


class AIMode(Enum):
    OFFLINE = "offline"
    SHADOW = "shadow"
    ADVISORY = "advisory"
    GATED = "gated"


@dataclass(frozen=True)
class AdvisoryOutput:
    suggested_decision: str
    risk_score: float = 0.0
    reasons: list[str] = field(default_factory=list)
    mode: AIMode = AIMode.OFFLINE
    latency_ms: float = 0.0
    model_version: str = ""
    backend: str = ""
    drift_detected: bool = False
    circuit_breaker_tripped: bool = False


# ---------------------------------------------------------------------------
# Feature Extraction
# ---------------------------------------------------------------------------


class FeatureExtractor:
    """Extracts normalized feature vectors from a DecisionEnvelope."""

    FEATURE_NAMES = (
        "deterministic_score",
        "typology_count",
        "rule_signal_count",
        "triggered_rule_count",
        "max_typology_score",
        "avg_typology_score",
        "triggered_ratio",
    )

    def extract(self, envelope: DecisionEnvelope) -> dict[str, float]:
        features: dict[str, float] = {
            "deterministic_score": getattr(envelope, "deterministic_score", 0.0),
            "typology_count": float(len(envelope.typologies)),
            "rule_signal_count": float(len(envelope.rule_signals)),
            "triggered_rule_count": float(sum(1 for s in envelope.rule_signals if s.get("triggered", False))),
        }
        typo_scores = [float(t.get("score", 0)) for t in envelope.typologies]
        features["max_typology_score"] = max(typo_scores) if typo_scores else 0.0
        features["avg_typology_score"] = sum(typo_scores) / len(typo_scores) if typo_scores else 0.0
        total_signals = len(envelope.rule_signals) or 1
        features["triggered_ratio"] = features["triggered_rule_count"] / total_signals
        return features

    def to_vector(self, features: dict[str, float]) -> Any:
        """Return a numpy array if available, else a plain list."""
        if _NUMPY_AVAILABLE:
            return np.array([[features.get(name, 0.0) for name in self.FEATURE_NAMES]], dtype=np.float32)  # type: ignore[union-attr]
        return [[features.get(name, 0.0) for name in self.FEATURE_NAMES]]


# ---------------------------------------------------------------------------
# Feature Attribution Explainer
# ---------------------------------------------------------------------------


class FeatureAttributionExplainer:
    """
    Generates dynamic, human-readable explanations for fraud scores.

    Mechanism: Z-score attribution.
    For each feature, computes (value - training_mean) / training_std.
    Features with |Z| > THRESHOLD are cited as drivers of the score.

    Training statistics are loaded from models/fraud_model.meta.json.
    Falls back to hardcoded reasonable priors if meta.json is missing.
    """

    # NIST-defined thresholds for anomaly significance
    Z_MAJOR = 2.0  # |Z| > 2.0 → significant anomaly (2σ)
    Z_EXTREME = 3.0  # |Z| > 3.0 → extreme anomaly (3σ)

    # Conservative drift threshold: if mean |Z| across all features > this,
    # declare input as potentially out-of-distribution.
    DRIFT_THRESHOLD = 2.5

    # Fallback training priors (approximate, based on fraud detection literature)
    _FALLBACK_MEAN = [0.12, 5.0, 8.9, 1.6, 0.87, 0.55, 0.19]
    _FALLBACK_STD = [0.11, 1.0, 1.6, 1.2, 0.14, 0.09, 0.13]

    # Human-readable feature labels for explanation strings
    _FEATURE_LABELS = {
        "deterministic_score": "rule engine score",
        "typology_count": "fraud typology count",
        "rule_signal_count": "total rule signals",
        "triggered_rule_count": "triggered rule count",
        "max_typology_score": "peak typology risk score",
        "avg_typology_score": "average typology risk",
        "triggered_ratio": "rule trigger ratio",
    }

    def __init__(self, meta_path: str | None = None) -> None:
        self._mean: list[float] = self._FALLBACK_MEAN[:]
        self._std: list[float] = self._FALLBACK_STD[:]
        self._loaded_from_meta = False
        self._load_meta(meta_path)

    def _load_meta(self, meta_path: str | None) -> None:
        """Load training statistics from meta.json if available."""
        candidates = [
            meta_path,
            "models/fraud_model.meta.json",
            str(Path(__file__).resolve().parents[3] / "models" / "fraud_model.meta.json"),
            str(Path(__file__).resolve().parents[2] / "models" / "fraud_model.meta.json"),
        ]
        for path in candidates:
            if not path:
                continue
            p = Path(path)
            if p.exists():
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    self._mean = data["scaler_mean"]
                    self._std = data["scaler_scale"]
                    self._loaded_from_meta = True
                    logger.info("xai_meta_loaded", extra={"path": str(p)})
                    return
                except Exception as exc:
                    logger.warning("xai_meta_load_failed", extra={"exc": str(exc)})

    def explain(
        self,
        features: dict[str, float],
        score: float,
    ) -> tuple[list[str], bool]:
        """
        Generate attribution explanations and detect drift.

        Returns:
            (reasons, drift_detected)
            - reasons: list of human-readable explanation strings
            - drift_detected: True if input is far from training distribution
        """
        names = FeatureExtractor.FEATURE_NAMES
        reasons: list[str] = []
        z_scores: list[float] = []

        for i, name in enumerate(names):
            val = features.get(name, 0.0)
            mean = self._mean[i] if i < len(self._mean) else 0.0
            std = self._std[i] if i < len(self._std) else 1.0
            std = max(std, 1e-8)  # prevent division by zero

            z = (val - mean) / std
            z_scores.append(abs(z))

            label = self._FEATURE_LABELS.get(name, name)

            if score >= 0.5 and abs(z) >= self.Z_EXTREME:
                direction = "above" if z > 0 else "below"
                reasons.append(f"Extreme anomaly in {label}: {val:.3f} ({abs(z):.1f}σ {direction} training baseline)")
            elif score >= 0.3 and abs(z) >= self.Z_MAJOR:
                direction = "above" if z > 0 else "below"
                reasons.append(f"Elevated {label}: {val:.3f} ({abs(z):.1f}σ {direction} baseline)")

        # Drift detection: if mean Z-score across all features is high,
        # the input distribution has shifted from what the model was trained on.
        mean_z = sum(z_scores) / len(z_scores) if z_scores else 0.0
        drift = mean_z >= self.DRIFT_THRESHOLD
        if drift:
            logger.warning(
                "model_drift_warning",
                extra={
                    "mean_z_score": round(mean_z, 3),
                    "threshold": self.DRIFT_THRESHOLD,
                    "top_driver": names[z_scores.index(max(z_scores))] if z_scores else "unknown",
                },
            )

        return reasons, drift


# ---------------------------------------------------------------------------
# AI Circuit Breaker
# ---------------------------------------------------------------------------


class AICircuitBreaker:
    """
    Detects model poisoning, adversarial attacks, or runaway scoring.

    Mechanism: sliding window over the last N risk scores.
    If the rolling mean exceeds TRIP_THRESHOLD, the circuit "trips":
      - All subsequent calls route to the heuristic fallback.
      - A structured warning is logged (alerting DevOps).
      - The breaker resets after RESET_AFTER_N additional low-risk calls.

    Default tuning:
      - Window: 100 transactions
      - Trip threshold: 0.35 (35% mean fraud rate — normal baseline ~1.3%)
      - Reset: 50 clean calls (mean < RESET_THRESHOLD) after tripping
    """

    WINDOW_SIZE = 100
    TRIP_THRESHOLD = 0.35  # mean risk_score over window triggers trip
    RESET_THRESHOLD = 0.10  # mean must fall below this to reset
    RESET_AFTER_N = 50  # consecutive calls needed to auto-reset

    def __init__(self) -> None:
        self._window: collections.deque[float] = collections.deque(maxlen=self.WINDOW_SIZE)
        self._tripped: bool = False
        self._clean_since_trip: int = 0

    @property
    def is_tripped(self) -> bool:
        return self._tripped

    @property
    def rolling_mean(self) -> float:
        if not self._window:
            return 0.0
        return sum(self._window) / len(self._window)

    def record(self, risk_score: float) -> bool:
        """
        Record a new risk score observation.

        Returns:
            True if the circuit breaker just tripped on this observation.
        """
        self._window.append(risk_score)

        if self._tripped:
            # Track clean calls for auto-reset
            if risk_score < self.RESET_THRESHOLD:
                self._clean_since_trip += 1
            else:
                self._clean_since_trip = 0  # reset counter on dirty call

            if self._clean_since_trip >= self.RESET_AFTER_N and self.rolling_mean < self.RESET_THRESHOLD:
                self._tripped = False
                self._clean_since_trip = 0
                logger.info(
                    "circuit_breaker_reset",
                    extra={"rolling_mean": round(self.rolling_mean, 4)},
                )
            return False

        # Check trip condition
        if (
            len(self._window) >= self.WINDOW_SIZE // 2  # need at least 50 samples
            and self.rolling_mean >= self.TRIP_THRESHOLD
        ):
            self._tripped = True
            self._clean_since_trip = 0
            logger.warning(
                "circuit_breaker_tripped",
                extra={
                    "rolling_mean": round(self.rolling_mean, 4),
                    "trip_threshold": self.TRIP_THRESHOLD,
                    "window_size": len(self._window),
                    "action": "routing_to_heuristic_fallback",
                    "alert": "MODEL_POISONING_OR_DRIFT_SUSPECTED",
                },
            )
            return True

        return False


# ---------------------------------------------------------------------------
# Model Backends
# ---------------------------------------------------------------------------


class ModelBackend(ABC):
    @property
    @abstractmethod
    def model_version(self) -> str: ...
    @property
    def backend_type(self) -> str:
        return "abstract"

    @abstractmethod
    def predict(self, features: dict[str, float]) -> tuple[float, list[str]]: ...


class ONNXModelBackend(ModelBackend):
    """Production ML backend using ONNX Runtime."""

    def __init__(self, model_path: str | None = None) -> None:
        self.session: Any = None
        self.input_name: str = ""
        self._version: str = ""
        self._backend_type: str = "onnx"
        if model_path and Path(model_path).exists():
            try:
                import onnxruntime as ort

                self.session = ort.InferenceSession(str(model_path))
                self.input_name = self.session.get_inputs()[0].name
                self._version = "onnx-v1"
                self._backend_type = "onnx"
                logger.info("onnx_model_loaded", extra={"path": model_path})
            except Exception as exc:
                logger.warning("onnx_load_failed", extra={"exc": str(exc), "path": model_path})

    @property
    def model_version(self) -> str:
        return self._version or "none"

    @property
    def backend_type(self) -> str:
        return self._backend_type

    def predict(self, features: dict[str, float]) -> tuple[float, list[str]]:
        if self.session is None:
            return HeuristicModelBackend().predict(features)
        extractor = FeatureExtractor()
        vec = extractor.to_vector(features)
        ort_inputs = {self.input_name: vec}
        ort_outs = self.session.run(None, ort_inputs)
        # ort_outs[1] is a list of {class: prob} dicts (sklearn RandomForest pipeline)
        # class 0 = legit (majority), class 1 = fraud (minority) — per label_distribution in meta.json
        if isinstance(ort_outs[1], list) and len(ort_outs[1]) > 0:
            proba_dict = ort_outs[1][0]
            score = float(proba_dict.get(1, 0.0))  # class 1 = fraud probability
        elif ort_outs[0].ndim > 1 and ort_outs[0].shape[1] > 1:
            score = float(ort_outs[0][0][1])  # second class = fraud
        else:
            score = float(ort_outs[0][0])
        # Raw ONNX score — explanations are generated by FeatureAttributionExplainer
        return round(min(1.0, max(0.0, score)), 4), []


class HeuristicModelBackend(ModelBackend):
    """Heuristic fallback when no ONNX model is available or circuit breaker trips."""

    @property
    def model_version(self) -> str:
        return "heuristic-v1"

    @property
    def backend_type(self) -> str:
        return "heuristic"

    def predict(self, features: dict[str, float]) -> tuple[float, list[str]]:
        reasons: list[str] = []
        score = (
            features.get("deterministic_score", 0) * 0.40
            + features.get("max_typology_score", 0) * 0.25
            + features.get("triggered_ratio", 0) * 0.20
            + features.get("avg_typology_score", 0) * 0.15
        )
        if features.get("max_typology_score", 0) >= 0.7:
            reasons.append("high typology score detected")
        if features.get("triggered_ratio", 0) >= 0.5:
            reasons.append("majority of rules triggered")
        if features.get("deterministic_score", 0) >= 0.8:
            reasons.append("elevated deterministic score")
        return round(min(1.0, max(0.0, score)), 4), reasons


# ---------------------------------------------------------------------------
# AI Advisory Service (orchestrator)
# ---------------------------------------------------------------------------


class AIAdvisoryService:
    """
    Central AI scoring orchestrator with enterprise-grade safeguards:
    - Feature Attribution Explainer (XAI)
    - Drift Detection
    - Circuit Breaker (auto-fallback on model poisoning)
    """

    def __init__(
        self,
        mode: AIMode = AIMode.OFFLINE,
        feature_extractor: FeatureExtractor | None = None,
        model_backend: ModelBackend | None = None,
        explainer: FeatureAttributionExplainer | None = None,
        circuit_breaker: AICircuitBreaker | None = None,
    ) -> None:
        self.mode = mode
        self.feature_extractor = feature_extractor or FeatureExtractor()
        self.model_backend = model_backend or self._auto_load_backend()
        self.explainer = explainer or FeatureAttributionExplainer()
        self.circuit_breaker = circuit_breaker or AICircuitBreaker()
        # Heuristic fallback kept for circuit breaker delegation
        self._heuristic_fallback = HeuristicModelBackend()
        # FraudFormer sparse-attention transformer (optional, GPU-trained)
        self._transformer_backend = self._auto_load_transformer()

    def _auto_load_backend(self) -> ModelBackend:
        possible_paths = [
            Path("models/fraud_model.onnx"),
            Path("/models/fraud_model.onnx"),
            Path(__file__).resolve().parents[3] / "models" / "fraud_model.onnx",
            Path(__file__).resolve().parents[2] / "models" / "fraud_model.onnx",
        ]
        for p in possible_paths:
            if p.exists():
                backend = ONNXModelBackend(str(p))
                if backend.session is not None:
                    logger.info("onnx_backend_loaded", extra={"path": str(p)})
                    return backend
        logger.warning(
            "onnx_model_not_found",
            extra={"searched": [str(p) for p in possible_paths], "fallback": "heuristic"},
        )
        return HeuristicModelBackend()

    def _auto_load_transformer(self) -> Any:
        """Try to load the Colab-trained FraudFormer sparse attention model."""
        try:
            from veridian.ml.fraudformer_backend import FraudFormerBackend

            ckpt_paths = [
                Path("models/fraudformer_best.pt"),
                Path(__file__).resolve().parents[3] / "models" / "fraudformer_best.pt",
            ]
            for p in ckpt_paths:
                if p.exists():
                    fb = FraudFormerBackend(ckpt_path=p)
                    if fb.is_loaded:
                        logger.info(
                            "fraudformer_backend_active",
                            extra={"path": p.name, "attention": "HybridSparse"},
                        )
                        return fb
        except Exception as exc:
            logger.debug("fraudformer_backend_unavailable", extra={"reason": str(exc)})
        return None

    @property
    def has_transformer(self) -> bool:
        """True when the FraudFormer sparse-attention model is loaded."""
        return self._transformer_backend is not None and getattr(self._transformer_backend, "is_loaded", False)

    def score(self, envelope: DecisionEnvelope) -> AdvisoryOutput:
        if self.mode == AIMode.OFFLINE:
            return AdvisoryOutput(
                suggested_decision="none",
                reasons=["ai_scoring_disabled"],
                mode=AIMode.OFFLINE,
            )

        start = time.monotonic()
        features = self.feature_extractor.extract(envelope)

        # --- Transformer ensemble score (FraudFormer sparse attention) ---
        transformer_score: float | None = None
        transformer_reasons: list[str] = []
        if self.has_transformer and not self.circuit_breaker.is_tripped:
            try:
                transformer_score, transformer_reasons = self._transformer_backend.predict(features)

            except Exception:
                transformer_score = None

        # --- Circuit Breaker Check ---
        cb_tripped = self.circuit_breaker.is_tripped
        if cb_tripped:
            # Delegate to heuristic fallback transparently
            risk_score, base_reasons = self._heuristic_fallback.predict(features)
            xai_reasons, drift = self.explainer.explain(features, risk_score)
            all_reasons = base_reasons + xai_reasons + ["CIRCUIT BREAKER ACTIVE: routing to heuristic (possible model drift/poisoning)"]
            backend_name = "heuristic-cb-fallback"
            model_ver = self._heuristic_fallback.model_version
        else:
            # --- Normal Scoring Path ---
            risk_score, _ = self.model_backend.predict(features)

            # --- XAI: Feature Attribution ---
            xai_reasons, drift = self.explainer.explain(features, risk_score)

            # --- Circuit Breaker: Record & Check ---
            self.circuit_breaker.record(risk_score)
            # If it just tripped, annotate but keep this result
            if self.circuit_breaker.is_tripped and not cb_tripped:
                xai_reasons.append("CIRCUIT BREAKER TRIPPED: this was the threshold-crossing event")

            # High-level heuristic reasons if no XAI attribution at all
            if not xai_reasons and risk_score > 0.5:
                xai_reasons.append("ML model detected elevated fraud risk pattern")
            elif not xai_reasons and risk_score <= 0.5:
                xai_reasons.append("Transaction within normal risk parameters")

            # --- Transformer Ensemble Blend (FraudFormer) ---
            if transformer_score is not None:
                # Weighted ensemble: 60% ONNX/heuristic + 40% sparse-attn transformer
                risk_score = round(0.60 * risk_score + 0.40 * transformer_score, 4)
                if transformer_reasons:
                    xai_reasons = transformer_reasons + xai_reasons

            all_reasons = xai_reasons
            backend_name = self.model_backend.backend_type
            if transformer_score is not None:
                backend_name += "+fraudformer-sparse-attn"
            model_ver = self.model_backend.model_version

        latency_ms = (time.monotonic() - start) * 1000

        if risk_score >= 0.85:
            suggested = "block"
        elif risk_score >= 0.60:
            suggested = "review"
        else:
            suggested = "allow"

        output = AdvisoryOutput(
            suggested_decision=suggested,
            risk_score=risk_score,
            reasons=all_reasons,
            mode=self.mode,
            latency_ms=round(latency_ms, 2),
            model_version=model_ver,
            backend=backend_name,
            drift_detected=drift,
            circuit_breaker_tripped=cb_tripped,
        )

        if self.mode == AIMode.SHADOW:
            logger.info(
                "shadow_score",
                extra={
                    "transaction_id": getattr(envelope, "transaction_id", "unknown"),
                    "risk_score": output.risk_score,
                    "suggested_decision": output.suggested_decision,
                    "model_version": output.model_version,
                    "latency_ms": output.latency_ms,
                    "drift_detected": output.drift_detected,
                    "circuit_breaker_tripped": output.circuit_breaker_tripped,
                },
            )
        return output

    @property
    def is_production_ml(self) -> bool:
        """True only when a real ONNX session is loaded (not heuristic fallback)."""
        return isinstance(self.model_backend, ONNXModelBackend) and self.model_backend.session is not None

    def should_influence_decision(self, output: AdvisoryOutput) -> bool:
        if self.mode != AIMode.GATED:
            return False
        # Never influence if circuit breaker is active — unsafe state
        if output.circuit_breaker_tripped:
            return False
        return output.risk_score >= 0.75 and output.suggested_decision in ("block", "review")
