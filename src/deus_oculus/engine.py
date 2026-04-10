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

Decision = str
SERVER_DERIVED_ONLY_FIELDS = frozenset({"deterministicDecision"})

REQUIRED_FIELDS = (
    "transactionId",
    "timestamp",
    "deterministicScore",
    "typologies",
    "ruleSignals",
)
ALLOWED_FIELDS = (*REQUIRED_FIELDS, "ai", "audit")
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
    from typing import cast
    with _DECISION_REQUEST_CONTRACT_PATH.open("r", encoding="utf-8") as contract_file:
        return cast("dict[str, Any]", json.load(contract_file))


def _deterministic_decision(score: float) -> Decision:
    if score >= 0.85:
        return "block"
    if score >= 0.60:
        return "review"
    return "allow"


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
    """Evaluate decision envelope and return deterministic + final decision and audit hash.

    Args:
        envelope: payload conforming to contracts/decision-envelope.schema.json;
            deterministicDecision is server-computed output and must not be supplied by clients.
        ai_enforcement: when False (default), AI remains advisory.
    """
    _validate_envelope(envelope)

    det_score = float(envelope["deterministicScore"])
    deterministic_decision = _deterministic_decision(det_score)
    final_decision = deterministic_decision

    ai = envelope.get("ai") or {}
    ai_score = ai.get("riskScore")

    # advisory-first by default; optional policy-gated influence
    if ai_enforcement and isinstance(ai_score, (int, float)) and ai_score >= 0.90 and final_decision != "block":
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
