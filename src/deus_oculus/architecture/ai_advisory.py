"""AI advisory boundary for shadow and controlled policy modes.

Provides a pluggable inference pipeline with multiple operating modes:
- offline:   AI scoring disabled, returns neutral output
- shadow:    AI runs in background, results logged but never influence decisions
- advisory:  AI results included in response, human decides
- gated:     AI can promote decisions to review (requires governance approval)
"""

from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .contracts import DecisionEnvelope

logger = logging.getLogger(__name__)


class AIMode(Enum):
    OFFLINE = "offline"
    SHADOW = "shadow"
    ADVISORY = "advisory"
    GATED = "gated"


@dataclass(frozen=True)
class AdvisoryOutput:
    """Result of AI model scoring."""
    suggested_decision: str
    risk_score: float = 0.0
    reasons: list[str] = field(default_factory=list)
    mode: AIMode = AIMode.OFFLINE
    latency_ms: float = 0.0
    model_version: str = ""


class FeatureExtractor:
    """Extracts normalized feature vectors from a DecisionEnvelope.

    This is the integration point for custom feature engineering.
    Extend this class to add domain-specific feature extraction.
    """

    def extract(self, envelope: DecisionEnvelope) -> dict[str, float]:
        """Extract numerical features from the envelope."""
        features: dict[str, float] = {
            "deterministic_score": envelope.deterministic_score,
            "typology_count": float(len(envelope.typologies)),
            "rule_signal_count": float(len(envelope.rule_signals)),
            "triggered_rule_count": float(
                sum(1 for s in envelope.rule_signals if s.get("triggered", False))
            ),
        }

        # Aggregate typology scores
        typo_scores = [float(t.get("score", 0)) for t in envelope.typologies]
        if typo_scores:
            features["max_typology_score"] = max(typo_scores)
            features["avg_typology_score"] = sum(typo_scores) / len(typo_scores)
        else:
            features["max_typology_score"] = 0.0
            features["avg_typology_score"] = 0.0

        # Ratio of triggered rules to total
        total_signals = len(envelope.rule_signals)
        features["triggered_ratio"] = (
            features["triggered_rule_count"] / total_signals if total_signals > 0 else 0.0
        )

        return features


class ModelBackend(ABC):
    """Abstract interface for ML model inference."""

    @property
    @abstractmethod
    def model_version(self) -> str:
        """Return the model version identifier."""

    @abstractmethod
    def predict(self, features: dict[str, float]) -> tuple[float, list[str]]:
        """Return (risk_score, reasons) from feature vector."""


class HeuristicModelBackend(ModelBackend):
    """Default heuristic-based scoring when no ML model is loaded.

    Uses a weighted combination of extracted features as a baseline.
    Replace this with a real model backend (ONNX, TFLite, etc.) in production.
    """

    @property
    def model_version(self) -> str:
        return "heuristic-v1"

    def predict(self, features: dict[str, float]) -> tuple[float, list[str]]:
        reasons: list[str] = []

        # Weighted score composition
        score = 0.0
        score += features.get("deterministic_score", 0) * 0.40
        score += features.get("max_typology_score", 0) * 0.25
        score += features.get("triggered_ratio", 0) * 0.20
        score += features.get("avg_typology_score", 0) * 0.15

        if features.get("max_typology_score", 0) >= 0.7:
            reasons.append("high typology score detected")
        if features.get("triggered_ratio", 0) >= 0.5:
            reasons.append("majority of rules triggered")
        if features.get("deterministic_score", 0) >= 0.8:
            reasons.append("elevated deterministic score")

        return round(min(1.0, max(0.0, score)), 4), reasons


class ONNXModelBackend(ModelBackend):
    """Production ML backend using ONNX Runtime.
    
    Expects an ONNX model that takes a float32 tensor of features 
    and outputs a risk score probability [0, 1].
    """
    
    def __init__(self, model_path: str, version: str = "onnx-v1"):
        import onnxruntime as ort
        self.session = ort.InferenceSession(model_path)
        self.input_name = self.session.get_inputs()[0].name
        self._version = version
        
    @property
    def model_version(self) -> str:
        return self._version
        
    def predict(self, features: dict[str, float]) -> tuple[float, list[str]]:
        import numpy as np
        # Ensure correct ordering and type
        vec = np.array([[
            features.get("deterministic_score", 0.0),
            features.get("typology_count", 0.0),
            features.get("rule_signal_count", 0.0),
            features.get("triggered_rule_count", 0.0),
            features.get("max_typology_score", 0.0),
            features.get("avg_typology_score", 0.0),
            features.get("triggered_ratio", 0.0),
        ]], dtype=np.float32)
        
        ort_inputs = {self.input_name: vec}
        ort_outs = self.session.run(None, ort_inputs)
        
        score = float(ort_outs[0][0][1] if ort_outs[0].shape[1] > 1 else ort_outs[0][0])
        
        reasons = []
        if score > 0.8:
            reasons.append("ML model identified high-confidence fraud pattern")
            
        return round(score, 4), reasons



class AIAdvisoryService:
    """Orchestrates AI scoring pipeline with mode-aware behavior.

    Usage:
        service = AIAdvisoryService(mode=AIMode.SHADOW)
        output = service.score(envelope)
        # In shadow mode, output is computed but flagged as shadow-only
    """

    def __init__(
        self,
        mode: AIMode = AIMode.OFFLINE,
        feature_extractor: FeatureExtractor | None = None,
        model_backend: ModelBackend | None = None,
    ) -> None:
        self.mode = mode
        self.feature_extractor = feature_extractor or FeatureExtractor()
        self.model_backend = model_backend or HeuristicModelBackend()

    def score(self, envelope: DecisionEnvelope) -> AdvisoryOutput:
        """Score the envelope through the AI pipeline."""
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

        # Determine suggested decision from risk score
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
        )

        # In shadow mode, log but mark as non-authoritative
        if self.mode == AIMode.SHADOW:
            logger.info(
                "shadow_score",
                extra={
                    "transaction_id": envelope.transaction_id,
                    "risk_score": output.risk_score,
                    "suggested_decision": output.suggested_decision,
                    "model_version": output.model_version,
                    "latency_ms": output.latency_ms,
                },
            )

        return output

    def should_influence_decision(self, output: AdvisoryOutput) -> bool:
        """Whether the AI output should influence the final decision.

        Only GATED mode allows AI to change decisions,
        and only when governance controls are satisfied.
        """
        if self.mode != AIMode.GATED:
            return False
        # In gated mode, only escalate (never downgrade)
        return output.risk_score >= 0.90 and output.suggested_decision in ("block", "review")
