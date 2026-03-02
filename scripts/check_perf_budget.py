#!/usr/bin/env python3
"""Validate load-test results against configurable performance budgets."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


DEFAULT_SUCCESS_STATUSES = (200,)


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
        statuses.add(int(piece))
    if not statuses:
        return set(DEFAULT_SUCCESS_STATUSES)
    return statuses


def _status_count(statuses: dict, status: int) -> int:
    return int(statuses.get(status, statuses.get(str(status), 0)))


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

    result = _load_json(args.input)
    success_statuses = _normalize_success_statuses(args.success_statuses)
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
