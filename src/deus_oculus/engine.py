"""Minimal deterministic + advisory decision engine.

This module provides a runnable baseline implementation aligned with ADR-0001/0002/0003:
- deterministic path is authoritative
- AI score is advisory by default
- audit hash is generated from canonical payload serialization
- rule engine integration for enhanced fraud pattern detection
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from .rules import RuleEngine

try:
    from .guardrails import build_few_shot_prompt, validate_ai_output
    _GUARDRAILS_AVAILABLE = True
except ImportError:
    _GUARDRAILS_AVAILABLE = False

Decision = str
SERVER_DERIVED_ONLY_FIELDS = frozenset({"deterministicDecision"})

# Cascading thresholds
BLOCK_THRESHOLD = 0.85      # immediate block, no AI consultation
REVIEW_THRESHOLD = 0.60     # review zone: AI advisory escalation
REVIEW_HALT_WINDOW_SECONDS = 300  # 5-minute halt window for review decisions

REQUIRED_FIELDS = (
    "transactionId",
    "timestamp",
    "typologies",
    "ruleSignals",
)
# deterministicScore is now optional; server recomputes it from ruleSignals
ALLOWED_FIELDS = (*REQUIRED_FIELDS, "deterministicScore", "ai", "audit")
TYPOLOGY_FIELDS = {"name", "score"}
RULE_SIGNAL_FIELDS = {"ruleId", "triggered", "weight"}
AI_FIELDS = {"riskScore", "reasons", "mode"}
AUDIT_FIELDS = {"artifactHash", "hashAlgo", "chainRef"}
AI_MODES = {"offline", "shadow", "advisory", "gated"}
_DECISION_REQUEST_CONTRACT_PATH = Path(__file__).resolve().parents[2] / "contracts" / "decision-envelope.schema.json"

# Shared rule engine instance
_rule_engine = RuleEngine()


def canonical_json_hash(payload: dict[str, Any], algo: str = "sha256") -> str:
    """Return a stable hash of payload using canonical JSON encoding."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    hasher = hashlib.new(algo)
    hasher.update(canonical.encode("utf-8"))
    return hasher.hexdigest()


@lru_cache(maxsize=1)
def _decision_request_contract() -> dict[str, Any]:
    with _DECISION_REQUEST_CONTRACT_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)  # type: ignore[no-any-return]


def _deterministic_decision(score: float) -> Decision:
    if score >= BLOCK_THRESHOLD:
        return "block"
    if score >= REVIEW_THRESHOLD:
        return "review"
    return "allow"


def _cascade_tier(score: float) -> str:
    """Return the cascade tier name for a given deterministic score.

    Tiers:
      fast-block  >= 0.85  — deterministic authoritative, no AI needed.
      escalate    0.60-0.85 — complex anomaly zone, route to AI for deeper reasoning.
      fast-allow  < 0.60   — low risk, AI advisory only if enforcement mode active.
    """
    if score >= BLOCK_THRESHOLD:
        return "fast-block"
    if score >= REVIEW_THRESHOLD:
        return "escalate"
    return "fast-allow"


def _compute_score_from_rules(rule_signals: list[Any]) -> float:
    """Compute deterministic score server-side from ruleSignals.

    Score = weighted average of triggered signals.
    Untriggered rules contribute 0.0, triggered rules contribute their weight.
    Falls back to 0.0 if no signals provided.
    """
    if not rule_signals:
        return 0.0
    total_weight = sum(float(sig.get("weight", 0.0)) for sig in rule_signals)
    if total_weight == 0.0:
        return 0.0
    triggered_weight = sum(
        float(sig.get("weight", 0.0))
        for sig in rule_signals
        if sig.get("triggered") is True
    )
    return min(1.0, triggered_weight / total_weight)


def _is_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    return True


def _format_timestamp_error(value: Any, *, field_name: str) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid RFC 3339 date-time") from exc


def _schema_path_to_field_name(path: str) -> str:
    if path == "$":
        return "envelope"
    return path.removeprefix("$.")


def _validate_against_schema(schema: dict[str, Any], value: Any, path: str = "$") -> None:
    schema_type = schema.get("type")
    field_name = _schema_path_to_field_name(path)
    if isinstance(schema_type, str) and not _is_type(value, schema_type):
        article = "an" if schema_type[:1] in {"a", "e", "i", "o", "u"} else "a"
        raise ValueError(f"{field_name} must be {article} {schema_type}")

    if "enum" in schema and value not in schema["enum"]:
        allowed = ", ".join(str(item) for item in schema["enum"])
        raise ValueError(f"{field_name} must be one of: {allowed}")

    if isinstance(value, str):
        min_length = schema.get("minLength")
        if isinstance(min_length, int) and len(value) < min_length:
            raise ValueError(f"{field_name} must be a non-empty string")
        if schema.get("format") == "date-time":
            _format_timestamp_error(value, field_name=field_name)

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        if isinstance(minimum, (int, float)) and isinstance(maximum, (int, float)):
            if value < minimum or value > maximum:
                raise ValueError(f"{field_name} must be in [{minimum},{maximum}]")
        elif isinstance(minimum, (int, float)) and value < minimum:
            raise ValueError(f"{field_name} must be >= {minimum}")
        elif isinstance(maximum, (int, float)) and value > maximum:
            raise ValueError(f"{field_name} must be <= {maximum}")

    if isinstance(value, list):
        min_items = schema.get("minItems")
        max_items = schema.get("maxItems")
        if isinstance(min_items, int) and len(value) < min_items:
            qualifier = "non-empty " if min_items == 1 else ""
            raise ValueError(f"{field_name} must be a {qualifier}array")
        if isinstance(max_items, int) and len(value) > max_items:
            raise ValueError(f"{field_name} must contain at most {max_items} item(s)")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(value):
                _validate_against_schema(item_schema, item, f"{path}[{index}]")

    if isinstance(value, dict):
        required = schema.get("required", [])
        for field in required:
            if field not in value:
                raise ValueError(f"{field_name} missing required field: {field}")

        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            unexpected = sorted(key for key in value if key not in properties)
            if unexpected:
                raise ValueError(f"{field_name} contains unexpected field(s): {', '.join(unexpected)}")

        for key, sub_schema in properties.items():
            if key in value and isinstance(sub_schema, dict):
                _validate_against_schema(sub_schema, value[key], f"{path}.{key}")


def _validate_envelope(envelope: dict[str, Any]) -> None:
    if not isinstance(envelope, dict):
        raise ValueError("envelope must be an object")

    server_derived_fields = sorted(set(envelope) & SERVER_DERIVED_ONLY_FIELDS)
    if server_derived_fields:
        raise ValueError(
            f"{', '.join(server_derived_fields)} is server-derived output and must not be supplied in request payloads"
        )

    _validate_against_schema(_decision_request_contract(), envelope)


def evaluate_transaction(envelope: dict[str, Any], ai_enforcement: bool = False) -> dict[str, Any]:
    """Cascading decision engine.

    Tiers:
    - fast-block (score >= 0.85): immediate deterministic block, AI skipped.
    - escalate (0.60-0.85): deterministic review + AI advisory with guardrails.
    - fast-allow (< 0.60): allow path, AI only overrides if enforcement mode.

    Review decisions include a reviewWindowSeconds field signalling the
    5-minute halt window during which the decision may be rolled back.
    """
    _validate_envelope(envelope)

    rule_signals: list[Any] = envelope.get("ruleSignals") or []
    det_score = _compute_score_from_rules(rule_signals)
    deterministic_decision = _deterministic_decision(det_score)
    cascade_tier = _cascade_tier(det_score)
    final_decision = deterministic_decision

    ai = envelope.get("ai") or {}
    ai_raw_score: float | None = ai.get("riskScore")
    ai_justification: str = ""
    ai_guardrail_passed = False
    ai_influenced = False

    # Cascading AI consultation
    if cascade_tier == "fast-block":
        # High confidence: deterministic is authoritative, AI not consulted.
        pass

    elif cascade_tier == "escalate":
        # Complex anomaly: validate AI output through guardrails before using it.
        if _GUARDRAILS_AVAILABLE and isinstance(ai_raw_score, (int, float)):
            guardrail_result = validate_ai_output({
                "riskScore": ai_raw_score,
                "justification": ai.get("reasons", ["AI advisory"])[0] if ai.get("reasons") else "AI advisory",
            })
            if guardrail_result.passed and guardrail_result.sanitized_output is not None:
                validated = guardrail_result.sanitized_output
                ai_raw_score = validated.risk_score
                ai_justification = validated.justification
                ai_guardrail_passed = True
                # AI can upgrade to block if score >= 0.90 in escalation zone
                if ai_raw_score >= 0.90 and final_decision != "block":
                    final_decision = "block"
                    ai_influenced = True
                elif ai_raw_score >= 0.70 and final_decision not in {"block", "review"}:
                    final_decision = "review"
                    ai_influenced = True

    elif cascade_tier == "fast-allow":
        # Low risk: AI can only influence if enforcement explicitly requested.
        if ai_enforcement and isinstance(ai_raw_score, (int, float)) and ai_raw_score >= 0.90:
            final_decision = "review"
            ai_influenced = True

    artifact = {
        "transactionId": envelope["transactionId"],
        "timestamp": envelope["timestamp"],
        "deterministicDecision": deterministic_decision,
        "finalDecision": final_decision,
        "deterministicScore": det_score,
        "aiRiskScore": ai_raw_score,
    }

    result: dict[str, Any] = {
        "deterministicDecision": deterministic_decision,
        "finalDecision": final_decision,
        "deterministicScore": det_score,
        "cascadeTier": cascade_tier,
        "aiInfluenced": ai_influenced,
        "aiGuardrailPassed": ai_guardrail_passed if cascade_tier == "escalate" else None,
        "audit": {
            "hashAlgo": "SHA-256",
            "artifactHash": canonical_json_hash(artifact, "sha256"),
        },
    }

    # 5-minute halt window for review decisions
    if final_decision == "review":
        result["reviewWindowSeconds"] = REVIEW_HALT_WINDOW_SECONDS

    if ai_justification:
        result["aiJustification"] = ai_justification

    return result


def evaluate_with_rules(envelope: dict[str, Any], ai_enforcement: bool = False) -> dict[str, Any]:
    """Enhanced evaluation using the rule engine for richer fraud pattern detection.

    This extends evaluate_transaction with rule-level detail including
    triggered rules, typology scores, and reason codes.
    """
    base_result = evaluate_transaction(envelope, ai_enforcement=ai_enforcement)

    # Run rule engine for enhanced analysis
    rule_result = _rule_engine.evaluate(envelope)

    return {
        **base_result,
        "ruleAnalysis": {
            "compositeScore": rule_result.composite_score,
            "triggeredRules": rule_result.triggered_rules,
            "reasons": rule_result.reasons,
            "typologyScores": [
                {"name": ts.name, "score": ts.score, "triggeredRules": ts.triggered_rules}
                for ts in rule_result.typology_scores
            ],
        },
    }
