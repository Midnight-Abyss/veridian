#!/usr/bin/env python3
"""Auditability smoke check for deterministic decision artifact hashing."""

from __future__ import annotations

import argparse
import json
from json import JSONDecodeError
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from deus_oculus.engine import canonical_json_hash, evaluate_transaction


class AuditVerificationError(ValueError):
    """Raised when a decision payload fails artifact-hash verification."""


def _build_artifact(envelope: dict, decision: dict) -> dict:
    required_envelope_fields = ("transactionId", "timestamp", "deterministicScore")
    for field in required_envelope_fields:
        if field not in envelope:
            raise AuditVerificationError(f"envelope missing required field: {field}")

    required_decision_fields = ("deterministicDecision", "finalDecision")
    for field in required_decision_fields:
        if field not in decision:
            raise AuditVerificationError(f"decision missing required field: {field}")

    return {
        "transactionId": envelope["transactionId"],
        "timestamp": envelope["timestamp"],
        "deterministicDecision": decision["deterministicDecision"],
        "finalDecision": decision["finalDecision"],
        "deterministicScore": float(envelope["deterministicScore"]),
        "aiRiskScore": (envelope.get("ai") or {}).get("riskScore"),
    }


def verify_decision_audit_hash(envelope: dict, decision: dict) -> None:
    audit = decision.get("audit")
    if not isinstance(audit, dict):
        raise AuditVerificationError("decision.audit must be an object")

    algo = audit.get("hashAlgo")
    if algo != "SHA-256":
        raise AuditVerificationError(f"unsupported hash algorithm: {algo!r}")

    expected_hash = audit.get("artifactHash")
    if not isinstance(expected_hash, str) or not expected_hash:
        raise AuditVerificationError("audit.artifactHash must be a non-empty string")

    computed = canonical_json_hash(_build_artifact(envelope, decision), "sha256")
    if computed != expected_hash:
        raise AuditVerificationError(f"artifact hash mismatch: expected={expected_hash} computed={computed}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run auditability smoke verification for decision artifact hashing")
    parser.add_argument("--envelope", default="examples/decision-envelope.example.json")
    parser.add_argument("--ai-enforcement", action="store_true")
    args = parser.parse_args()

    envelope_path = Path(args.envelope)
    try:
        raw = envelope_path.read_text(encoding="utf-8")
        envelope = json.loads(raw)
    except FileNotFoundError:
        print("AUDIT_VERIFY_INVALID")
        print(f"- envelope file not found: {envelope_path}")
        return 2
    except JSONDecodeError:
        print("AUDIT_VERIFY_INVALID")
        print(f"- envelope file is not valid JSON: {envelope_path}")
        return 2

    try:
        decision = evaluate_transaction(envelope, ai_enforcement=args.ai_enforcement)
        verify_decision_audit_hash(envelope, decision)
    except (AuditVerificationError, ValueError) as exc:
        print("AUDIT_VERIFY_FAIL")
        print(f"- {exc}")
        return 1

    print("AUDIT_VERIFY_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
