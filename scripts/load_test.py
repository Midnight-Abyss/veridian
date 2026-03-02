#!/usr/bin/env python3
"""Simple HTTP load harness for Deus Oculus decision endpoints."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import statistics
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    if pct <= 0:
        return min(values)
    if pct >= 100:
        return max(values)
    ordered = sorted(values)
    rank = (len(ordered) - 1) * (pct / 100)
    low = int(rank)
    high = min(len(ordered) - 1, low + 1)
    weight = rank - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def build_payload(index: int) -> dict:
    return {
        "transactionId": f"tx-load-{index:08d}",
        "timestamp": "2026-01-01T00:00:00Z",
        "deterministicScore": 0.75,
        "deterministicDecision": "review",
        "typologies": [{"name": "velocity", "score": 0.75}],
        "ruleSignals": [{"ruleId": "velocity-24h", "triggered": True, "weight": 1.0}],
    }


def send_once(
    base_url: str,
    token: str,
    tenant_id: str,
    index: int,
    timeout_s: float = 10.0,
    retries: int = 0,
    retry_backoff_ms: int = 100,
) -> tuple[int, float]:
    payload = build_payload(index)
    req = Request(
        base_url.rstrip("/") + "/v1/decisions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "X-Tenant-Id": tenant_id,
        },
        method="POST",
    )

    started = time.perf_counter()
    attempts = max(0, retries) + 1

    for attempt in range(attempts):
        try:
            with urlopen(req, timeout=timeout_s) as resp:
                status = resp.status
                _ = resp.read()
                elapsed_ms = (time.perf_counter() - started) * 1000
                return status, elapsed_ms
        except HTTPError as exc:
            status = exc.code
            _ = exc.read()
            elapsed_ms = (time.perf_counter() - started) * 1000
            return status, elapsed_ms
        except (URLError, TimeoutError):
            if attempt < attempts - 1:
                time.sleep(max(retry_backoff_ms, 0) / 1000)
                continue
            elapsed_ms = (time.perf_counter() - started) * 1000
            return 0, elapsed_ms
        except Exception:
            if attempt < attempts - 1:
                time.sleep(max(retry_backoff_ms, 0) / 1000)
                continue
            elapsed_ms = (time.perf_counter() - started) * 1000
            return 0, elapsed_ms

    elapsed_ms = (time.perf_counter() - started) * 1000
    return 0, elapsed_ms


def run_load(
    base_url: str,
    token: str,
    tenant_id: str,
    requests_total: int,
    concurrency: int,
    timeout_s: float = 10.0,
    retries: int = 0,
    retry_backoff_ms: int = 100,
) -> dict:
    statuses: dict[int, int] = {}
    latencies_ms: list[float] = []

    started = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [
            pool.submit(send_once, base_url, token, tenant_id, i, timeout_s, retries, retry_backoff_ms)
            for i in range(requests_total)
        ]
        for fut in concurrent.futures.as_completed(futures):
            status, elapsed_ms = fut.result()
            statuses[status] = statuses.get(status, 0) + 1
            latencies_ms.append(elapsed_ms)

    duration_s = max(time.perf_counter() - started, 1e-9)

    return {
        "requests": requests_total,
        "concurrency": concurrency,
        "timeout_s": timeout_s,
        "retries": retries,
        "retry_backoff_ms": retry_backoff_ms,
        "status_counts": statuses,
        "duration_s": duration_s,
        "throughput_rps": requests_total / duration_s,
        "latency_ms": {
            "min": min(latencies_ms) if latencies_ms else 0.0,
            "mean": statistics.mean(latencies_ms) if latencies_ms else 0.0,
            "p50": percentile(latencies_ms, 50),
            "p95": percentile(latencies_ms, 95),
            "max": max(latencies_ms) if latencies_ms else 0.0,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run simple HTTP load test against Deus Oculus API")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--token", required=True)
    parser.add_argument("--tenant-id", default="bank-a")
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--timeout-s", type=float, default=10.0)
    parser.add_argument("--retries", type=int, default=0)
    parser.add_argument("--retry-backoff-ms", type=int, default=100)
    args = parser.parse_args()

    result = run_load(
        base_url=args.base_url,
        token=args.token,
        tenant_id=args.tenant_id,
        requests_total=max(1, args.requests),
        concurrency=max(1, args.concurrency),
        timeout_s=max(0.1, args.timeout_s),
        retries=max(0, args.retries),
        retry_backoff_ms=max(0, args.retry_backoff_ms),
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
