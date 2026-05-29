"""Core domain contracts used across architecture components."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class DecisionEnvelope:
    transaction_id: str
    timestamp: str
    deterministic_score: float
    typologies: list[dict[str, Any]]
    rule_signals: list[dict[str, Any]]


@dataclass(frozen=True)
class DecisionResult:
    deterministic_decision: str
    final_decision: str
    reasons: list[str] = field(default_factory=list)
    audit_hash: str = ""
