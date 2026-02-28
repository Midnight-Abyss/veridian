"""Event routing boundary for future rule graph orchestration."""

from __future__ import annotations

from .contracts import DecisionEnvelope


class EventDirector:
    """Routes normalized events through rule and typology processors."""

    def dispatch(self, envelope: DecisionEnvelope) -> DecisionEnvelope:
        """Current scaffold behavior passes through normalized envelope."""
        return envelope
