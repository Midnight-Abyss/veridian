"""Top-level orchestrator skeleton showing target runtime composition."""

from __future__ import annotations

from .ai_advisory import AIAdvisoryService
from .audit_gateway import AuditGateway
from .contracts import DecisionEnvelope, DecisionResult
from .event_director import EventDirector


class DecisionOrchestrator:
    """Coordinates core deterministic path, advisory, and audit hashing."""

    def __init__(self) -> None:
        self.event_director = EventDirector()
        self.ai_advisory = AIAdvisoryService()
        self.audit_gateway = AuditGateway()

    def evaluate(self, envelope: DecisionEnvelope) -> DecisionResult:
        directed = self.event_director.dispatch(envelope)
        advisory = self.ai_advisory.score(directed)
        deterministic_decision = "review" if directed.deterministic_score >= 0.5 else "allow"
        artifact_hash = self.audit_gateway.create_artifact_hash(
            {
                "transactionId": directed.transaction_id,
                "deterministicDecision": deterministic_decision,
                "advisoryDecision": advisory.suggested_decision,
            }
        )
        return DecisionResult(
            deterministic_decision=deterministic_decision,
            final_decision=deterministic_decision,
            reasons=advisory.reasons,
            audit_hash=artifact_hash,
        )
