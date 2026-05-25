#!/usr/bin/env python3
"""Validate load-test results against configurable performance budgets."""

from __future__ import annotations

import argparse
import json
import sys
from json import JSONDecodeError
from pathlib import Path
from typing import Any

DEFAULT_SUCCESS_STATUSES = (200,)


class PerfResultValidationError(ValueError):
    """Raised when a load-test result document does not match expected shape."""


class PerfBudgetArgumentError(ValueError):
    """Raised when perf-budget CLI thresholds are invalid."""


def _load_json(path: str) -> dict:
    if path == "-":
        try:
            return json.load(sys.stdin)  # type: ignore[no-any-return]
        except JSONDecodeError as exc:
            raise PerfResultValidationError("stdin input is not valid JSON") from exc

    try:
        raw = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise PerfResultValidationError(f"input file not found: {path}") from exc

    try:
        return json.loads(raw)  # type: ignore[no-any-return]
    except JSONDecodeError as exc:
        raise PerfResultValidationError(f"input file is not valid JSON: {path}") from exc


def _normalize_success_statuses(raw: str) -> set[int]:
    statuses: set[int] = set()
    for piece in raw.split(","):
        piece = piece.strip()
        if not piece:
            continue
        try:
            code = int(piece)
        except ValueError as exc:
            raise PerfBudgetArgumentError(f"invalid success status code: {piece!r}") from exc
        if code < 100 or code > 599:
            raise PerfBudgetArgumentError(f"success status code out of range: {code}")
        statuses.add(code)
    if not statuses:
        return set(DEFAULT_SUCCESS_STATUSES)
    return statuses


def _validate_threshold_args(*, max_p95_ms: float, min_success_rate: float, min_rps: float) -> None:
    if max_p95_ms <= 0:
        raise PerfBudgetArgumentError("max-p95-ms must be > 0")
    if min_success_rate < 0 or min_success_rate > 1:
        raise PerfBudgetArgumentError("min-success-rate must be within [0,1]")
    if min_rps < 0:
        raise PerfBudgetArgumentError("min-rps must be >= 0")


def _status_count(statuses: dict, status: int) -> int:
    return int(statuses.get(status, statuses.get(str(status), 0)))


def _ensure_number(value: Any, field_path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PerfResultValidationError(f"{field_path} must be a number")
    return float(value)


def validate_result_shape(result: dict[str, Any]) -> None:
    """Validate a load-harness JSON document has required perf-budget fields."""
    if not isinstance(result, dict):
        raise PerfResultValidationError("result payload must be a JSON object")

    requests = result.get("requests")
    if isinstance(requests, bool) or not isinstance(requests, int) or requests < 0:
        raise PerfResultValidationError("requests must be a non-negative integer")

    status_counts = result.get("status_counts")
    if not isinstance(status_counts, dict):
        raise PerfResultValidationError("status_counts must be an object")

    for key, count in status_counts.items():
        if isinstance(key, str):
            if not key.isdigit():
                raise PerfResultValidationError("status_counts keys must be integer status codes")
        elif not isinstance(key, int):
            raise PerfResultValidationError("status_counts keys must be integer status codes")

        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise PerfResultValidationError("status_counts values must be non-negative integers")

    total_status_counts = sum(int(v) for v in status_counts.values())
    if total_status_counts != requests:
        raise PerfResultValidationError(
            f"status_counts total ({total_status_counts}) must equal requests ({requests})"
        )

    latency = result.get("latency_ms")
    if not isinstance(latency, dict):
        raise PerfResultValidationError("latency_ms must be an object")

    _ensure_number(latency.get("p95"), "latency_ms.p95")

    _ensure_number(result.get("duration_s"), "duration_s")

    throughput_rps = result.get("throughput_rps")
    if throughput_rps is not None:
        _ensure_number(throughput_rps, "throughput_rps")


def evaluate_budget(
    result: dict,
    *,
    max_p95_ms: float,
    min_success_rate: float,
    min_rps: float,
    success_statuses: set[int] | None = None,
) -> list[str]:
    failures: list[str] = []
    requests = int(result.get("requests", 0))
    statuses = result.get("status_counts", {}) or {}
    latency = result.get("latency_ms") or {}
    p95 = float(latency.get("p95", 0.0))
    duration_s = float(result.get("duration_s", 0.0))
    throughput_rps = float(result.get("throughput_rps", 0.0))

    success_codes = success_statuses or set(DEFAULT_SUCCESS_STATUSES)
    success = sum(_status_count(statuses, code) for code in success_codes)

    success_rate = (success / requests) if requests else 0.0
    rps = throughput_rps if throughput_rps > 0 else ((requests / duration_s) if duration_s > 0 else 0.0)

    if p95 > max_p95_ms:
        failures.append(f"p95 latency {p95:.2f}ms exceeds budget {max_p95_ms:.2f}ms")
    if success_rate < min_success_rate:
        failures.append(f"success rate {success_rate:.3f} below budget {min_success_rate:.3f}")
    if rps < min_rps:
        failures.append(f"throughput {rps:.2f} rps below budget {min_rps:.2f} rps")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate load-test output against performance thresholds")
    parser.add_argument("--input", default="-", help="Path to JSON output from scripts/load_test.py or '-' for stdin")
    parser.add_argument("--max-p95-ms", type=float, default=250.0)
    parser.add_argument("--min-success-rate", type=float, default=0.995)
    parser.add_argument("--min-rps", type=float, default=20.0)
    parser.add_argument(
        "--success-statuses",
        default="200",
        help="Comma-separated HTTP statuses treated as successful responses (default: 200)",
    )
    args = parser.parse_args()

    try:
        _validate_threshold_args(
            max_p95_ms=args.max_p95_ms,
            min_success_rate=args.min_success_rate,
            min_rps=args.min_rps,
        )
        success_statuses = _normalize_success_statuses(args.success_statuses)
    except PerfBudgetArgumentError as exc:
        print("PERF_BUDGET_CONFIG_INVALID")
        print(f"- {exc}")
        return 2

    result = _load_json(args.input)
    try:
        validate_result_shape(result)
    except PerfResultValidationError as exc:
        print("PERF_RESULT_INVALID")
        print(f"- {exc}")
        return 2

    failures = evaluate_budget(
        result,
        max_p95_ms=args.max_p95_ms,
        min_success_rate=args.min_success_rate,
        min_rps=args.min_rps,
        success_statuses=success_statuses,
    )

    if failures:
        print("PERF_BUDGET_FAIL")
        for msg in failures:
            print(f"- {msg}")
        return 1

    print("PERF_BUDGET_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
