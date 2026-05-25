#!/usr/bin/env python3
"""Performance benchmark for Deus Oculus API.

Runs configurable concurrent load tests against the decision endpoint
and reports latency percentiles, throughput, and error rates.

Usage:
    # Start the server first, then:
    python scripts/benchmark.py --url http://localhost:8080 --rps 100 --duration 30

    # Quick smoke test
    python scripts/benchmark.py --url http://localhost:8080 --rps 10 --duration 5
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


@dataclass
class BenchmarkConfig:
    base_url: str = "http://localhost:8080"
    rps: int = 50
    duration_seconds: int = 30
    concurrency: int = 10
    jwt_token: str = ""
    tenant_id: str = "bench-tenant"


@dataclass
class RequestResult:
    status: int
    latency_ms: float
    error: str = ""


@dataclass
class BenchmarkReport:
    total_requests: int = 0
    successful: int = 0
    failed: int = 0
    latencies_ms: list[float] = field(default_factory=list)
    errors: dict[str, int] = field(default_factory=dict)
    elapsed_seconds: float = 0.0

    def add(self, result: RequestResult) -> None:
        self.total_requests += 1
        self.latencies_ms.append(result.latency_ms)
        if 200 <= result.status < 300:
            self.successful += 1
        else:
            self.failed += 1
            key = f"HTTP {result.status}" if not result.error else result.error
            self.errors[key] = self.errors.get(key, 0) + 1

    def summary(self) -> str:
        if not self.latencies_ms:
            return "No requests completed."

        sorted_lat = sorted(self.latencies_ms)
        p50 = sorted_lat[len(sorted_lat) // 2]
        p95 = sorted_lat[int(len(sorted_lat) * 0.95)]
        p99 = sorted_lat[int(len(sorted_lat) * 0.99)]

        lines = [
            "",
            "═" * 60,
            "  DEUS OCULUS PERFORMANCE BENCHMARK REPORT",
            "═" * 60,
            f"  Total Requests  : {self.total_requests}",
            f"  Successful      : {self.successful}",
            f"  Failed          : {self.failed}",
            f"  Error Rate      : {self.failed / max(1, self.total_requests) * 100:.1f}%",
            f"  Duration        : {self.elapsed_seconds:.1f}s",
            f"  Throughput      : {self.total_requests / max(0.1, self.elapsed_seconds):.1f} req/s",
            "",
            "  Latency Percentiles:",
            f"    P50           : {p50:.1f} ms",
            f"    P95           : {p95:.1f} ms",
            f"    P99           : {p99:.1f} ms",
            f"    Min           : {min(sorted_lat):.1f} ms",
            f"    Max           : {max(sorted_lat):.1f} ms",
            f"    Mean          : {statistics.mean(sorted_lat):.1f} ms",
            f"    Stdev         : {statistics.stdev(sorted_lat):.1f} ms" if len(sorted_lat) > 1 else "",
        ]

        if self.errors:
            lines.append("")
            lines.append("  Errors:")
            for err, count in sorted(self.errors.items()):
                lines.append(f"    {err}: {count}")

        lines.append("═" * 60)
        return "\n".join(lines)


def _make_payload() -> dict[str, Any]:
    return {
        "transactionId": f"bench-{uuid.uuid4().hex[:12]}",
        "timestamp": "2026-04-08T12:00:00Z",
        "deterministicScore": 0.65,
        "typologies": [
            {"name": "rapid-transfers", "score": 0.7},
            {"name": "new-beneficiary", "score": 0.5},
        ],
        "ruleSignals": [
            {"ruleId": "velocity-24h", "triggered": True, "weight": 0.6},
            {"ruleId": "geo-distance", "triggered": False, "weight": 0.2},
        ],
    }


def _send_request(config: BenchmarkConfig) -> RequestResult:
    payload = _make_payload()
    headers = {
        "Content-Type": "application/json",
        "X-Tenant-Id": config.tenant_id,
    }
    if config.jwt_token:
        headers["Authorization"] = f"Bearer {config.jwt_token}"

    data = json.dumps(payload).encode()
    req = Request(
        f"{config.base_url}/v1/decisions",
        data=data,
        headers=headers,
        method="POST",
    )

    start = time.perf_counter()
    try:
        with urlopen(req, timeout=10) as resp:
            resp.read()
            latency = (time.perf_counter() - start) * 1000
            return RequestResult(status=resp.status, latency_ms=latency)
    except HTTPError as exc:
        latency = (time.perf_counter() - start) * 1000
        return RequestResult(status=exc.code, latency_ms=latency, error=str(exc.reason))
    except URLError as exc:
        latency = (time.perf_counter() - start) * 1000
        return RequestResult(status=0, latency_ms=latency, error=f"connection_error: {exc.reason}")
    except Exception as exc:
        latency = (time.perf_counter() - start) * 1000
        return RequestResult(status=0, latency_ms=latency, error=str(exc))


def run_benchmark(config: BenchmarkConfig) -> BenchmarkReport:
    report = BenchmarkReport()
    1.0 / max(1, config.rps)
    total_requests = config.rps * config.duration_seconds

    print(f"🚀 Starting benchmark: {config.rps} rps x {config.duration_seconds}s = {total_requests} requests")
    print(f"   Target: {config.base_url}")
    print(f"   Concurrency: {config.concurrency}")
    print()

    start = time.perf_counter()

    with ThreadPoolExecutor(max_workers=config.concurrency) as pool:
        futures = []
        for i in range(total_requests):
            if i > 0 and i % config.rps == 0:
                # Pace to the next second boundary
                elapsed = time.perf_counter() - start
                target = i / config.rps
                if target > elapsed:
                    time.sleep(target - elapsed)

            futures.append(pool.submit(_send_request, config))

        for future in as_completed(futures):
            report.add(future.result())

    report.elapsed_seconds = time.perf_counter() - start
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Deus Oculus Performance Benchmark")
    parser.add_argument("--url", default="http://localhost:8080", help="Base URL")
    parser.add_argument("--rps", type=int, default=50, help="Requests per second")
    parser.add_argument("--duration", type=int, default=30, help="Duration in seconds")
    parser.add_argument("--concurrency", type=int, default=10, help="Thread pool size")
    parser.add_argument("--jwt-token", default="", help="JWT bearer token")
    parser.add_argument("--tenant-id", default="bench-tenant", help="Tenant ID")
    parser.add_argument("--json-output", action="store_true", help="Output as JSON")
    args = parser.parse_args()

    config = BenchmarkConfig(
        base_url=args.url,
        rps=args.rps,
        duration_seconds=args.duration,
        concurrency=args.concurrency,
        jwt_token=args.jwt_token,
        tenant_id=args.tenant_id,
    )

    report = run_benchmark(config)

    if args.json_output:
        sorted_lat = sorted(report.latencies_ms) if report.latencies_ms else [0]
        print(
            json.dumps(
                {
                    "total_requests": report.total_requests,
                    "successful": report.successful,
                    "failed": report.failed,
                    "elapsed_seconds": round(report.elapsed_seconds, 2),
                    "throughput_rps": round(report.total_requests / max(0.1, report.elapsed_seconds), 1),
                    "p50_ms": round(sorted_lat[len(sorted_lat) // 2], 1),
                    "p95_ms": round(sorted_lat[int(len(sorted_lat) * 0.95)], 1),
                    "p99_ms": round(sorted_lat[int(len(sorted_lat) * 0.99)], 1),
                    "errors": report.errors,
                },
                indent=2,
            )
        )
    else:
        print(report.summary())

    # Exit with error if >5% failure rate
    error_rate = report.failed / max(1, report.total_requests)
    return 1 if error_rate > 0.05 else 0


if __name__ == "__main__":
    raise SystemExit(main())
