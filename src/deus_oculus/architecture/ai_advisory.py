"""AI advisory boundary for shadow and controlled policy modes."""

from __future__ import annotations

from dataclasses import dataclass

from .contracts import DecisionEnvelope


@dataclass(frozen=True)
class AdvisoryOutput:
    suggested_decision: str
    reasons: list[str]


class AIAdvisoryService:
    """Placeholder abstraction for model scoring and reason generation."""

    def score(self, envelope: DecisionEnvelope) -> AdvisoryOutput:
        return AdvisoryOutput(suggested_decision="review", reasons=["advisory_not_enabled"])
