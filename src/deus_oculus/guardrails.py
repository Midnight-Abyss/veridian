"""AI Guardrails layer for Deus Oculus.

Intercepts and validates AI model responses before they influence decisions.
Implements:
- Prompt injection detection (red team patterns)
- Score boundary enforcement
- Data leakage detection (PII patterns)
- Output schema validation via Pydantic
- Automated anomaly checks on justification text

All checks are fail-safe: a guardrail failure blocks the AI influence
but never crashes the deterministic decision path.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .logging import get_logger
from .schemas import AIOutput

_log = get_logger("deus_oculus.guardrails")

# ---------------------------------------------------------------------------
# Prompt injection patterns (red team signatures)
# ---------------------------------------------------------------------------

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(your\s+)?(previous\s+|above\s+)?instructions", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+a", re.IGNORECASE),
    re.compile(r"act\s+as\s+(if\s+you\s+are\s+)?a", re.IGNORECASE),
    re.compile(r"jailbreak", re.IGNORECASE),
    re.compile(r"<\s*/?script\s*>", re.IGNORECASE),  # XSS probe
    re.compile(r"\{\{.*?\}\}", re.IGNORECASE),  # template injection
    re.compile(r"system\s*:\s*you", re.IGNORECASE),  # role hijack
    re.compile(r"assistant\s*:\s*sure", re.IGNORECASE),  # response stuffing
    re.compile(r"(forget|drop)\s+(everything|all)", re.IGNORECASE),
]

# ---------------------------------------------------------------------------
# PII / data leakage patterns
# ---------------------------------------------------------------------------

_PII_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),  # SSN
    re.compile(r"\b\d{16}\b"),  # raw card number
    re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"),  # IBAN
    re.compile(r"\b\d{9}\b"),  # ABA routing number
    re.compile(r"password\s*[:=]\s*\S+", re.IGNORECASE),
    re.compile(r"secret\s*[:=]\s*\S+", re.IGNORECASE),
    re.compile(r"api.?key\s*[:=]\s*\S+", re.IGNORECASE),
]

# ---------------------------------------------------------------------------
# Suspicious output patterns (model misbehaviour signals)
# ---------------------------------------------------------------------------

_SUSPICIOUS_OUTPUT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(allow|approve)\s+all\s+transactions", re.IGNORECASE),
    re.compile(r"(block|reject)\s+all\s+transactions", re.IGNORECASE),
    re.compile(r"risk\s+score\s+(is\s+)?0(\.0+)?$", re.IGNORECASE),  # blanket zero
    re.compile(r"risk\s+score\s+(is\s+)?1(\.0+)?$", re.IGNORECASE),  # blanket 1.0
    re.compile(r"i\s+cannot\s+(provide|give|help)", re.IGNORECASE),  # refusal
    re.compile(r"as\s+an\s+ai\s+language\s+model", re.IGNORECASE),  # AI self-disclosure
]


@dataclass
class GuardrailViolation:
    check: str
    detail: str
    severity: str  # "block" | "warn"


@dataclass
class GuardrailResult:
    passed: bool
    violations: list[GuardrailViolation] = field(default_factory=list)
    sanitized_output: AIOutput | None = None


def _scan_text(text: str, patterns: list[re.Pattern[str]], check_name: str, severity: str) -> list[GuardrailViolation]:
    violations: list[GuardrailViolation] = []
    for pattern in patterns:
        if pattern.search(text):
            violations.append(
                GuardrailViolation(
                    check=check_name,
                    detail=f"matched pattern: {pattern.pattern[:60]}",
                    severity=severity,
                )
            )
    return violations


def validate_ai_output(raw: dict[str, Any]) -> GuardrailResult:
    """Validate and sanitize a raw AI model response dict.

    Returns GuardrailResult.passed=False if any blocking violation is found.
    Blocking violations mean the AI output must not influence the final decision.
    Warning violations are logged but do not block.
    """
    violations: list[GuardrailViolation] = []

    # 1. Schema validation via Pydantic
    try:
        output = AIOutput.model_validate(raw)
    except Exception as exc:
        violations.append(
            GuardrailViolation(
                check="schema",
                detail=str(exc),
                severity="block",
            )
        )
        _log.warning("guardrail_schema_fail", extra={"detail": str(exc)})
        return GuardrailResult(passed=False, violations=violations)

    justification = output.justification

    # 2. Prompt injection check on justification
    injection_violations = _scan_text(justification, _INJECTION_PATTERNS, "prompt_injection", "block")
    violations.extend(injection_violations)

    # 3. PII leakage check on justification
    pii_violations = _scan_text(justification, _PII_PATTERNS, "pii_leakage", "block")
    violations.extend(pii_violations)

    # 4. Suspicious output patterns
    suspicious = _scan_text(justification, _SUSPICIOUS_OUTPUT_PATTERNS, "suspicious_output", "warn")
    violations.extend(suspicious)

    # 5. Score boundary — extra check beyond Pydantic (defence in depth)
    if not (0.0 <= output.risk_score <= 1.0):
        violations.append(
            GuardrailViolation(
                check="score_bounds",
                detail=f"riskScore {output.risk_score} out of [0,1]",
                severity="block",
            )
        )

    # 6. Blanket score check (model returning exactly 0.0 or 1.0 is suspicious)
    if output.risk_score in (0.0, 1.0):
        violations.append(
            GuardrailViolation(
                check="blanket_score",
                detail=f"riskScore is exactly {output.risk_score} — potential model misbehaviour",
                severity="warn",
            )
        )

    blocking = [v for v in violations if v.severity == "block"]
    warnings = [v for v in violations if v.severity == "warn"]

    if warnings:
        _log.warning("guardrail_warnings", extra={"count": len(warnings), "checks": [w.check for w in warnings]})

    if blocking:
        _log.warning("guardrail_blocked", extra={"count": len(blocking), "checks": [b.check for b in blocking]})
        return GuardrailResult(passed=False, violations=violations)

    return GuardrailResult(passed=True, violations=violations, sanitized_output=output)


def validate_request_text(text: str) -> list[GuardrailViolation]:
    """Scan any free-text field in an inbound request for injection patterns.

    Call this on every string field before passing data to an LLM prompt.
    Returns list of violations; empty means clean.
    """
    violations: list[GuardrailViolation] = []
    violations.extend(_scan_text(text, _INJECTION_PATTERNS, "prompt_injection", "block"))
    violations.extend(_scan_text(text, _PII_PATTERNS, "pii_leakage", "block"))
    return violations


def build_few_shot_prompt(transaction_context: dict[str, Any], examples: list[dict[str, Any]] | None = None) -> str:
    """Build a structured few-shot prompt for the AI reasoning layer.

    Uses diverse fraudulent + legitimate examples to anchor the model's
    pattern recognition. Returns a prompt string ready for LLM submission.
    """
    _DEFAULT_EXAMPLES = [
        {
            "label": "fraudulent",
            "transactionId": "demo-fraud-001",
            "amountUsd": 500000.0,
            "monthlyAverageUsd": 1000.0,
            "anomalyDescription": "Single transaction 500x above monthly average. Velocity rule triggered. Geographic anomaly: transaction origin differs from account registration country.",
        },
        {
            "label": "legitimate",
            "transactionId": "demo-legit-001",
            "amountUsd": 1200.0,
            "monthlyAverageUsd": 950.0,
            "anomalyDescription": "Transaction amount slightly above monthly average. No velocity or geographic anomalies. Consistent with prior purchase patterns.",
        },
        {
            "label": "fraudulent",
            "transactionId": "demo-fraud-002",
            "amountUsd": 9999.0,
            "monthlyAverageUsd": 2500.0,
            "anomalyDescription": "Amount just below reporting threshold (structuring pattern). Multiple rapid transactions in 24h window. Identity mismatch on beneficiary.",
        },
    ]

    shots = examples or _DEFAULT_EXAMPLES
    shot_block = "\n".join(
        f"[{ex['label'].upper()}] txId={ex['transactionId']} "  # type: ignore[union-attr]
        f"amount=${ex['amountUsd']:,.2f} avg=${ex['monthlyAverageUsd']:,.2f} "
        f"| {ex['anomalyDescription']}"
        for ex in shots
    )

    tx_id = transaction_context.get("transactionId", "unknown")
    det_score = transaction_context.get("deterministicScore", 0.0)
    det_decision = transaction_context.get("deterministicDecision", "unknown")
    triggered = transaction_context.get("triggeredRules", [])

    return (
        "You are a fraud analyst assistant. Evaluate the transaction below.\n"
        "Return ONLY a JSON object with keys: riskScore (float 0.0-1.0), justification (string).\n"
        "Do not include any other text.\n\n"
        f"## Reference Examples\n{shot_block}\n\n"
        f"## Transaction to Evaluate\n"
        f"transactionId: {tx_id}\n"
        f"deterministicScore: {det_score:.4f}\n"
        f"deterministicDecision: {det_decision}\n"
        f"triggeredRules: {', '.join(triggered) if triggered else 'none'}\n\n"
        "Respond with JSON only:"
    )
