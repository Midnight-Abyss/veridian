"""Health check module for Deus Oculus.

Provides detailed health and readiness probes with degraded state
detection, component-level status, and version metadata.

Usage:
    from deus_oculus.health import HealthChecker

    checker = HealthChecker(repo=repo, version="0.3.0")
    status = checker.liveness()    # {"status": "ok"}
    status = checker.readiness()   # {"status": "ready", "checks": {...}}
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ComponentCheck:
    """Result of a single health check component."""

    name: str
    status: str  # "ok", "degraded", "unavailable"
    latency_ms: float = 0.0
    message: str = ""


@dataclass
class HealthStatus:
    """Aggregated health status."""

    status: str  # "ok", "ready", "degraded", "unavailable"
    version: str = ""
    uptime_seconds: float = 0.0
    checks: list[ComponentCheck] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"status": self.status}
        if self.version:
            result["version"] = self.version
        if self.uptime_seconds:
            result["uptimeSeconds"] = round(self.uptime_seconds, 1)
        if self.checks:
            result["checks"] = {
                c.name: {
                    "status": c.status,
                    "latencyMs": round(c.latency_ms, 2),
                    **({"message": c.message} if c.message else {}),
                }
                for c in self.checks
            }
        return result


class HealthChecker:
    """Production health checker with component probes.

    Checks database connectivity and reports degraded state
    when components are impaired but still partially functional.
    """

    def __init__(
        self,
        repo: Any = None,
        version: str = "0.3.0",
        rate_limiter: Any = None,
    ) -> None:
        self._repo = repo
        self._version = version
        self._rate_limiter = rate_limiter
        self._start_time = time.monotonic()

    def uptime(self) -> float:
        return time.monotonic() - self._start_time

    def liveness(self) -> HealthStatus:
        """Simple liveness — the process is alive and responding."""
        return HealthStatus(status="ok", version=self._version)

    def readiness(self) -> HealthStatus:
        """Deep readiness check — all components must be operational."""
        checks: list[ComponentCheck] = []

        # Database check
        if self._repo is not None:
            db_check = self._check_database()
            checks.append(db_check)

        # Determine aggregate status
        statuses = {c.status for c in checks}
        if "unavailable" in statuses:
            aggregate = "unavailable"
        elif "degraded" in statuses:
            aggregate = "degraded"
        else:
            aggregate = "ready"

        return HealthStatus(
            status=aggregate,
            version=self._version,
            uptime_seconds=self.uptime(),
            checks=checks,
        )

    def _check_database(self) -> ComponentCheck:
        start = time.perf_counter()
        try:
            ok = self._repo.ping()
            latency = (time.perf_counter() - start) * 1000
            if ok:
                return ComponentCheck(name="database", status="ok", latency_ms=latency)
            return ComponentCheck(name="database", status="unavailable", latency_ms=latency, message="ping returned False")
        except Exception as exc:
            latency = (time.perf_counter() - start) * 1000
            return ComponentCheck(name="database", status="unavailable", latency_ms=latency, message=str(exc))
