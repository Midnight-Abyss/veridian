"""AI advisory boundary for shadow and controlled policy modes.

Provides a pluggable inference pipeline with multiple operating modes:
- offline:   AI scoring disabled, returns neutral output
- shadow:    AI runs in background, results logged but never influence decisions
- advisory: AI results included in response, human decides
- gated:     AI can promote decisions to review (requires governance approval)
"""

from __future__ import annotations

import logging
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    from .contracts import DecisionEnvelope

logger = logging.getLogger(__name__)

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

class FeatureExtractor:
    """Extracts normalized feature vectors from a DecisionEnvelope."""

    def extract(self, envelope: DecisionEnvelope) -> dict[str, float]:
        features: dict[str, float] = {
            "deterministic_score": getattr(envelope, "deterministic_score", 0.0),
            "typology_count": float(len(envelope.typologies)),
            "rule_signal_count": float(len(envelope.rule_signals)),
            "triggered_rule_count": float(
                sum(1 for s in envelope.rule_signals if s.get("triggered", False))
            ),
        }
        typo_scores = [float(t.get("score", 0)) for t in envelope.typologies]
        features["max_typology_score"] = max(typo_scores) if typo_scores else 0.0
        features["avg_typology_score"] = sum(typo_scores) / len(typo_scores) if typo_scores else 0.0
        total_signals = len(envelope.rule_signals) or 1
        features["triggered_ratio"] = features["triggered_rule_count"] / total_signals
        return features

    FEATURE_NAMES = (
        "deterministic_score",
        "typology_count",
        "rule_signal_count",
        "triggered_rule_count",
        "max_typology_score",
        "avg_typology_score",
        "triggered_ratio",
    )

    def to_vector(self, features: dict[str, float]) -> np.ndarray:
        return np.array([[features.get(name, 0.0) for name in self.FEATURE_NAMES]], dtype=np.float32)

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
        score = float(ort_outs[0][0][1] if ort_outs[0].ndim > 1 and ort_outs[0].shape[1] > 1 else ort_outs[0][0])
        reasons = []
        if score > 0.8:
            reasons.append("ML model identified high-confidence fraud pattern")
        return round(min(1.0, max(0.0, score)), 4), reasons

class HeuristicModelBackend(ModelBackend):
    """Heuristic fallback when no ONNX model is available."""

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

class AIAdvisoryService:
    def __init__(
        self,
        mode: AIMode = AIMode.OFFLINE,
        feature_extractor: FeatureExtractor | None = None,
        model_backend: ModelBackend | None = None,
    ) -> None:
        self.mode = mode
        self.feature_extractor = feature_extractor or FeatureExtractor()
        self.model_backend = model_backend or self._auto_load_backend()

    def _auto_load_backend(self) -> ModelBackend:
        possible_paths = [
            Path("models/fraud_model.onnx"),
            Path("/models/fraud_model.onnx"),
            Path(__file__).resolve().parents[2] / "models" / "fraud_model.onnx",
        ]
        for p in possible_paths:
            if p.exists():
                backend = ONNXModelBackend(str(p))
                if backend.session is not None:
                    return backend
        return HeuristicModelBackend()

    def score(self, envelope: DecisionEnvelope) -> AdvisoryOutput:
        if self.mode == AIMode.OFFLINE:
            return AdvisoryOutput(
                suggested_decision="none",
                reasons=["ai_scoring_disabled"],
                mode=AIMode.OFFLINE,
            )
        start = time.monotonic()
        features = self.feature_extractor.extract(envelope)
        risk_score, reasons = self.model_backend.predict(features)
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
            reasons=reasons,
            mode=self.mode,
            latency_ms=round(latency_ms, 2),
            model_version=self.model_backend.model_version,
            backend=self.model_backend.backend_type,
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
                },
            )
        return output

    def should_influence_decision(self, output: AdvisoryOutput) -> bool:
        if self.mode != AIMode.GATED:
            return False
        return output.risk_score >= 0.90 and output.suggested_decision in ("block", "review")
