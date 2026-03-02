#!/usr/bin/env python3
"""Validate load-test results against configurable performance budgets."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


DEFAULT_SUCCESS_STATUSES = (200,)


class PerfResultValidationError(ValueError):
    pass


def _load_json(path: str) -> dict:
    if path == "-":
        return json.load(sys.stdin)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _normalize_success_statuses(raw: str) -> set[int]:
    statuses: set[int] = set()
    for piece in raw.split(","):
        piece = piece.strip()
        if not piece:
            continue
        code = int(piece)
        if code < 100 or code > 599:
            raise ValueError(f"invalid HTTP status code: {code}")
        statuses.add(code)
    if not statuses:
        return set(DEFAULT_SUCCESS_STATUSES)
    return statuses


def _status_count(statuses: dict, status: int) -> int:
    return int(statuses.get(status, statuses.get(str(status), 0)))


def _total_status_count(statuses: dict) -> int:
    total = 0
    for key, value in statuses.items():
        try:
            _ = int(key)
        except (TypeError, ValueError):
            raise PerfResultValidationError(f"status_counts key is not an integer status: {key!r}")
        count = int(value)
        if count < 0:
            raise PerfResultValidationError(f"status_counts[{key!r}] must be >= 0")
        total += count
    return total


def _effective_rps(result: dict) -> float:
    requests = int(result.get("requests", 0))
    duration_s = float(result.get("duration_s", 0.0))
    throughput_rps = float(result.get("throughput_rps", 0.0))
    if throughput_rps > 0:
        return throughput_rps
    if duration_s > 0:
        return requests / duration_s
    return 0.0


def validate_result_shape(result: dict) -> None:
    if not isinstance(result, dict):
        raise PerfResultValidationError("result must be a JSON object")
    if "requests" not in result:
        raise PerfResultValidationError("missing required field: requests")
    if "status_counts" not in result:
        raise PerfResultValidationError("missing required field: status_counts")
    if "latency_ms" not in result:
        raise PerfResultValidationError("missing required field: latency_ms")

    requests = int(result["requests"])
    if requests < 0:
        raise PerfResultValidationError("requests must be >= 0")

    status_counts = result["status_counts"]
    if not isinstance(status_counts, dict):
        raise PerfResultValidationError("status_counts must be an object")
    total_statuses = _total_status_count(status_counts)
    if total_statuses > requests:
        raise PerfResultValidationError(
            f"sum(status_counts)={total_statuses} exceeds requests={requests}"
        )

    latency = result["latency_ms"]
    if not isinstance(latency, dict):
        raise PerfResultValidationError("latency_ms must be an object")
    if "p95" not in latency:
        raise PerfResultValidationError("latency_ms.p95 is required")
    p95 = float(latency["p95"])
    if p95 < 0:
        raise PerfResultValidationError("latency_ms.p95 must be >= 0")


def evaluate_budget(
    result: dict,
    *,
    max_p95_ms: float,
    min_success_rate: float,
    min_rps: float,
    success_statuses: set[int] | None = None,
) -> list[str]:
    validate_result_shape(result)

    failures: list[str] = []
    requests = int(result.get("requests", 0))
    statuses = result.get("status_counts", {}) or {}
    latency = result.get("latency_ms") or {}
    p95 = float(latency.get("p95", 0.0))

    success_codes = success_statuses or set(DEFAULT_SUCCESS_STATUSES)
    success = sum(_status_count(statuses, code) for code in success_codes)
    success = min(success, requests)

    success_rate = (success / requests) if requests else 0.0
    rps = _effective_rps(result)

    if p95 > max_p95_ms:
        failures.append(f"p95 latency {p95:.2f}ms exceeds budget {max_p95_ms:.2f}ms")
    if success_rate < min_success_rate:
        failures.append(f"success rate {success_rate:.3f} below budget {min_success_rate:.3f}")
    if rps < min_rps:
        failures.append(f"throughput {rps:.2f} rps below budget {min_rps:.2f} rps")
    return failures


def evaluate_regression(
    current: dict,
    baseline: dict,
    *,
    max_p95_regression_pct: float,
    max_rps_drop_pct: float,
) -> list[str]:
    validate_result_shape(current)
    validate_result_shape(baseline)

    failures: list[str] = []
    current_p95 = float((current.get("latency_ms") or {}).get("p95", 0.0))
    baseline_p95 = float((baseline.get("latency_ms") or {}).get("p95", 0.0))

    current_rps = _effective_rps(current)
    baseline_rps = _effective_rps(baseline)

    if baseline_p95 > 0:
        p95_regression_pct = ((current_p95 - baseline_p95) / baseline_p95) * 100
        if p95_regression_pct > max_p95_regression_pct:
            failures.append(
                f"p95 regression {p95_regression_pct:.2f}% exceeds allowed {max_p95_regression_pct:.2f}%"
            )

    if baseline_rps > 0:
        rps_drop_pct = ((baseline_rps - current_rps) / baseline_rps) * 100
        if rps_drop_pct > max_rps_drop_pct:
            failures.append(f"rps drop {rps_drop_pct:.2f}% exceeds allowed {max_rps_drop_pct:.2f}%")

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
    parser.add_argument("--baseline-input", default="", help="Optional baseline perf result JSON for regression checks")
    parser.add_argument("--max-p95-regression-pct", type=float, default=25.0)
    parser.add_argument("--max-rps-drop-pct", type=float, default=20.0)
    args = parser.parse_args()

    if not (0.0 <= args.min_success_rate <= 1.0):
        print("PERF_BUDGET_INVALID_INPUT: min-success-rate must be in [0,1]")
        return 2
    if args.max_p95_ms < 0 or args.min_rps < 0:
        print("PERF_BUDGET_INVALID_INPUT: max-p95-ms and min-rps must be >= 0")
        return 2

    result = _load_json(args.input)
    try:
        success_statuses = _normalize_success_statuses(args.success_statuses)
        failures = evaluate_budget(
            result,
            max_p95_ms=args.max_p95_ms,
            min_success_rate=args.min_success_rate,
            min_rps=args.min_rps,
            success_statuses=success_statuses,
        )
        if args.baseline_input:
            baseline = _load_json(args.baseline_input)
            failures.extend(
                evaluate_regression(
                    result,
                    baseline,
                    max_p95_regression_pct=max(0.0, args.max_p95_regression_pct),
                    max_rps_drop_pct=max(0.0, args.max_rps_drop_pct),
                )
            )
    except (OSError, ValueError, PerfResultValidationError) as exc:
        print(f"PERF_BUDGET_INVALID_INPUT: {exc}")
        return 2

    if failures:
        print("PERF_BUDGET_FAIL")
        for msg in failures:
            print(f"- {msg}")
        return 1

    print("PERF_BUDGET_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
