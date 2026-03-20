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
SERVER_DERIVED_ONLY_FIELDS = frozenset({"deterministicDecision"})

REQUIRED_FIELDS = (
    "transactionId",
    "timestamp",
    "deterministicScore",
    "typologies",
    "ruleSignals",
)
ALLOWED_FIELDS = REQUIRED_FIELDS + ("ai", "audit")
TYPOLOGY_FIELDS = {"name", "score"}
RULE_SIGNAL_FIELDS = {"ruleId", "triggered", "weight"}
AI_FIELDS = {"riskScore", "reasons", "mode"}
AUDIT_FIELDS = {"artifactHash", "hashAlgo", "chainRef"}
AI_MODES = {"offline", "shadow", "advisory", "gated"}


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


def _reject_unexpected_fields(value: dict[str, Any], allowed: set[str], *, context: str) -> None:
    unexpected = sorted(set(value) - allowed)
    if unexpected:
        raise ValueError(f"{context} contains unexpected field(s): {', '.join(unexpected)}")


def _require_string(value: Any, *, field_name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _require_string_array(value: Any, *, field_name: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{field_name} must be a non-empty array of strings")
    for index, item in enumerate(value):
        _require_string(item, field_name=f"{field_name}[{index}]")
    return value


def _require_score(value: Any, *, field_name: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"{field_name} must be numeric")
    if value < 0 or value > 1:
        raise ValueError(f"{field_name} must be in [0,1]")
    return float(value)


def _validate_typologies(typologies: Any) -> None:
    if not isinstance(typologies, list) or not typologies:
        raise ValueError("typologies must be a non-empty array")
    for index, typology in enumerate(typologies):
        if not isinstance(typology, dict):
            raise ValueError(f"typologies[{index}] must be an object")
        _reject_unexpected_fields(typology, TYPOLOGY_FIELDS, context=f"typologies[{index}]")
        for field in ("name", "score"):
            if field not in typology:
                raise ValueError(f"typologies[{index}] missing required field: {field}")
        _require_string(typology["name"], field_name=f"typologies[{index}].name")
        _require_score(typology["score"], field_name=f"typologies[{index}].score")


def _validate_rule_signals(rule_signals: Any) -> None:
    if not isinstance(rule_signals, list) or not rule_signals:
        raise ValueError("ruleSignals must be a non-empty array")
    for index, rule_signal in enumerate(rule_signals):
        if not isinstance(rule_signal, dict):
            raise ValueError(f"ruleSignals[{index}] must be an object")
        _reject_unexpected_fields(rule_signal, RULE_SIGNAL_FIELDS, context=f"ruleSignals[{index}]")
        for field in ("ruleId", "triggered"):
            if field not in rule_signal:
                raise ValueError(f"ruleSignals[{index}] missing required field: {field}")
        _require_string(rule_signal["ruleId"], field_name=f"ruleSignals[{index}].ruleId")
        if not isinstance(rule_signal["triggered"], bool):
            raise ValueError(f"ruleSignals[{index}].triggered must be boolean")
        if "weight" in rule_signal:
            _require_score(rule_signal["weight"], field_name=f"ruleSignals[{index}].weight")


def _validate_ai(ai: Any) -> None:
    if not isinstance(ai, dict):
        raise ValueError("ai must be an object")
    _reject_unexpected_fields(ai, AI_FIELDS, context="ai")
    if "riskScore" in ai:
        _require_score(ai["riskScore"], field_name="ai.riskScore")
    if "reasons" in ai:
        _require_string_array(ai["reasons"], field_name="ai.reasons")
    if "mode" in ai and ai["mode"] not in AI_MODES:
        raise ValueError("ai.mode must be one of: advisory, gated, offline, shadow")


def _validate_audit(audit: Any) -> None:
    if not isinstance(audit, dict):
        raise ValueError("audit must be an object")
    _reject_unexpected_fields(audit, AUDIT_FIELDS, context="audit")
    for field, value in audit.items():
        _require_string(value, field_name=f"audit.{field}")


def _validate_envelope(envelope: dict[str, Any]) -> None:
    server_derived_fields = sorted(set(envelope) & SERVER_DERIVED_ONLY_FIELDS)
    if server_derived_fields:
        raise ValueError(
            f"{', '.join(server_derived_fields)} is server-derived output and must not be supplied in request payloads"
        )
    _reject_unexpected_fields(envelope, set(ALLOWED_FIELDS), context="envelope")
    for key in REQUIRED_FIELDS:
        if key not in envelope:
            raise ValueError(f"missing required field: {key}")

    _require_string(envelope["transactionId"], field_name="transactionId")
    _require_string(envelope["timestamp"], field_name="timestamp")
    _require_score(envelope["deterministicScore"], field_name="deterministicScore")
    _validate_typologies(envelope["typologies"])
    _validate_rule_signals(envelope["ruleSignals"])

    if "ai" in envelope:
        _validate_ai(envelope["ai"])
    if "audit" in envelope:
        _validate_audit(envelope["audit"])


def evaluate_transaction(envelope: dict[str, Any], ai_enforcement: bool = False) -> dict[str, Any]:
    """Evaluate decision envelope and return deterministic + final decision and audit hash.

    Args:
        envelope: payload conforming to contracts/decision-envelope.schema.json;
            deterministicDecision is server-computed and must not be supplied by clients.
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
