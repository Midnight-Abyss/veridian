"""Minimal deterministic + advisory decision engine.

This module provides a runnable baseline implementation aligned with ADR-0001/0002/0003:
- deterministic path is authoritative
- AI score is advisory by default
- audit hash is generated from canonical payload serialization
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

Decision = str

REQUIRED_FIELDS = (
    "transactionId",
    "timestamp",
    "deterministicScore",
    "typologies",
    "ruleSignals",
)


def canonical_json_hash(payload: dict[str, Any], algo: str = "sha256") -> str:
    """Return a stable hash of payload using canonical JSON encoding."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    hasher = hashlib.new(algo)
    hasher.update(canonical.encode("utf-8"))
    return hasher.hexdigest()


def _deterministic_decision(score: float) -> Decision:
    if score >= 0.85:
        return "block"
    if score >= 0.60:
        return "review"
    return "allow"


def _validate_envelope(envelope: dict[str, Any]) -> None:
    for key in REQUIRED_FIELDS:
        if key not in envelope:
            raise ValueError(f"missing required field: {key}")

    det_score = envelope["deterministicScore"]
    if not isinstance(det_score, (int, float)):
        raise ValueError("deterministicScore must be numeric")
    if det_score < 0 or det_score > 1:
        raise ValueError("deterministicScore must be in [0,1]")

    if not isinstance(envelope["typologies"], list):
        raise ValueError("typologies must be an array")
    if not isinstance(envelope["ruleSignals"], list):
        raise ValueError("ruleSignals must be an array")


def evaluate_transaction(envelope: dict[str, Any], ai_enforcement: bool = False) -> dict[str, Any]:
    """Evaluate decision envelope and return deterministic + final decision and audit hash.

    Args:
        envelope: payload conforming to contracts/decision-envelope.schema.json
        ai_enforcement: when False (default), AI remains advisory.
    """
    _validate_envelope(envelope)

    det_score = float(envelope["deterministicScore"])
    deterministic_decision = _deterministic_decision(det_score)
    final_decision = deterministic_decision

    ai = envelope.get("ai") or {}
    ai_score = ai.get("riskScore")

    # advisory-first by default; optional policy-gated influence
    if ai_enforcement and isinstance(ai_score, (int, float)):
        if ai_score >= 0.90 and final_decision != "block":
            final_decision = "review"

    artifact = {
        "transactionId": envelope["transactionId"],
        "timestamp": envelope["timestamp"],
        "deterministicDecision": deterministic_decision,
        "finalDecision": final_decision,
        "deterministicScore": det_score,
        "aiRiskScore": ai_score,
    }

    return {
        "deterministicDecision": deterministic_decision,
        "finalDecision": final_decision,
        "audit": {
            "hashAlgo": "SHA-256",
            "artifactHash": canonical_json_hash(artifact, "sha256"),
        },
    }
