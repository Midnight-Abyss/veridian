"""HTTP middleware components for Deus Oculus.

Thread-safe rate limiting, in-memory metrics collection,
Prometheus rendering, and shared handler state.
"""

from __future__ import annotations

import contextlib
import copy
import json
import os
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from http.server import BaseHTTPRequestHandler


@dataclass
class _TenantRateWindow:
    events: deque[float]
    last_seen_at: float


class TenantRateLimiter:
    """Thread-safe per-tenant sliding-window limiter.

    Supports two backends:
    - In-memory (default, single-process only)
    - Redis (set redis_url to enable distributed mode)

    ``_tenant_windows`` is shared across handler threads, so the prune/check/
    append flow must execute while holding one shared mutex.
    """

    def __init__(self, limit_per_minute: int, redis_url: str = "") -> None:
        self.limit_per_minute = max(1, limit_per_minute)
        self._redis_url = redis_url
        self._redis: Any = None
        self._state_lock = threading.Lock()
        self._tenant_windows: dict[str, _TenantRateWindow] = {}
        if redis_url:
            import redis
            self._redis = redis.from_url(redis_url)

    def _prune_stale_windows_locked(self, threshold: float) -> None:
        stale_tenants = [
            tenant_id
            for tenant_id, window in self._tenant_windows.items()
            if not window.events and window.last_seen_at < threshold
        ]
        for tenant_id in stale_tenants:
            del self._tenant_windows[tenant_id]

    def allow(self, tenant_id: str) -> bool:
        now = time.monotonic()
        threshold = now - 60.0
        with self._state_lock:
            return self._allow_locked(tenant_id, now=now, threshold=threshold)

    def _allow_locked(self, tenant_id: str, *, now: float, threshold: float) -> bool:
        window = self._tenant_windows.setdefault(
            tenant_id,
            _TenantRateWindow(events=deque(), last_seen_at=now),
        )
        self._refresh_window_locked(window, now=now, threshold=threshold)
        allowed = len(window.events) < self.limit_per_minute
        if allowed:
            window.events.append(now)
        self._prune_stale_windows_locked(threshold)
        return allowed

    def _refresh_window_locked(self, window: _TenantRateWindow, *, now: float, threshold: float) -> None:
        while window.events and window.events[0] < threshold:
            window.events.popleft()
        window.last_seen_at = now


class InMemoryMetrics:
    """Thread-safe request metrics collected by all handler threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests_total: dict[tuple[str, str, int], int] = defaultdict(int)
        self.duration_sum_seconds: dict[tuple[str, str], float] = defaultdict(float)
        self.duration_count: dict[tuple[str, str], int] = defaultdict(int)

    def observe(self, method: str, path: str, status: int, duration_s: float) -> None:
        with self._lock:
            self.requests_total[(method, path, status)] += 1
            self.duration_sum_seconds[(method, path)] += duration_s
            self.duration_count[(method, path)] += 1

    def snapshot(self) -> tuple[dict[tuple[str, str, int], int], dict[tuple[str, str], float], dict[tuple[str, str], int]]:
        with self._lock:
            return (
                dict(self.requests_total),
                dict(self.duration_sum_seconds),
                dict(self.duration_count),
            )

    def render_prometheus(self) -> str:
        requests_total, duration_sum_seconds, duration_count = self.snapshot()
        lines = [
            "# HELP deus_oculus_http_requests_total Total HTTP requests",
            "# TYPE deus_oculus_http_requests_total counter",
        ]
        for (method, path, status), value in sorted(requests_total.items()):
            lines.append(f'deus_oculus_http_requests_total{{method="{method}",path="{path}",status="{status}"}} {value}')

        lines += [
            "# HELP deus_oculus_http_request_duration_seconds_sum Sum of request durations in seconds",
            "# TYPE deus_oculus_http_request_duration_seconds_sum counter",
        ]
        for (method, path), sum_val in sorted(duration_sum_seconds.items()):
            lines.append(f'deus_oculus_http_request_duration_seconds_sum{{method="{method}",path="{path}"}} {sum_val:.6f}')

        lines += [
            "# HELP deus_oculus_http_request_duration_seconds_count Count of request durations",
            "# TYPE deus_oculus_http_request_duration_seconds_count counter",
        ]
        for (method, path), count_val in sorted(duration_count.items()):
            lines.append(f'deus_oculus_http_request_duration_seconds_count{{method="{method}",path="{path}"}} {count_val}')
        return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class HandlerSharedState:
    """Shared mutable server state for threaded handlers."""
    rate_limiter: TenantRateLimiter
    metrics: InMemoryMetrics
    defense_orchestrator: Any | None = None  # Optional DefenseOrchestrator


def clone_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a detached payload so per-request mutation never leaks across threads."""
    return copy.deepcopy(payload)


def json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict[str, Any], request_id: str) -> None:
    """Write a JSON response with standard security headers."""
    encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(encoded)))
    handler.send_header("X-Request-Id", request_id)
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(encoded)


@dataclass(frozen=True)
class CORSConfig:
    """CORS configuration for the API.

    Defaults are permissive for development. In production, restrict
    allowed_origins to your specific frontend domain(s).
    """
    enabled: bool = False
    allowed_origins: tuple[str, ...] = ("*",)
    allowed_methods: tuple[str, ...] = ("GET", "POST", "OPTIONS")
    allowed_headers: tuple[str, ...] = ("Authorization", "Content-Type", "X-API-Key", "X-Request-Id")
    expose_headers: tuple[str, ...] = ("X-Request-Id",)
    max_age_seconds: int = 86400
    allow_credentials: bool = False


def apply_cors_headers(handler: BaseHTTPRequestHandler, cors: CORSConfig, origin: str | None = None) -> None:
    """Apply CORS response headers based on the config and request origin."""
    if not cors.enabled:
        return

    # Determine the origin to echo back
    if "*" in cors.allowed_origins:
        handler.send_header("Access-Control-Allow-Origin", "*")
    elif origin and origin in cors.allowed_origins:
        handler.send_header("Access-Control-Allow-Origin", origin)
        handler.send_header("Vary", "Origin")
    else:
        return  # Origin not allowed, skip CORS headers

    handler.send_header("Access-Control-Allow-Methods", ", ".join(cors.allowed_methods))
    handler.send_header("Access-Control-Allow-Headers", ", ".join(cors.allowed_headers))
    handler.send_header("Access-Control-Expose-Headers", ", ".join(cors.expose_headers))
    handler.send_header("Access-Control-Max-Age", str(cors.max_age_seconds))
    if cors.allow_credentials:
        handler.send_header("Access-Control-Allow-Credentials", "true")


def handle_cors_preflight(handler: BaseHTTPRequestHandler, cors: CORSConfig) -> bool:
    """Handle an OPTIONS preflight request. Returns True if handled."""
    if not cors.enabled:
        return False
    origin = handler.headers.get("Origin")
    handler.send_response(204)
    apply_cors_headers(handler, cors, origin)
    handler.send_header("Content-Length", "0")
    handler.end_headers()
    return True


# --------------------------------------------------------------------------
# Redis-backed distributed rate limiter (production)
# --------------------------------------------------------------------------

class RedisRateLimiter:
    """Thread-safe per-tenant sliding-window limiter backed by Redis.

    Falls back to in-process TenantRateLimiter when Redis is unavailable.
    Requires redis-py: pip install redis
    """

    def __init__(self, limit_per_minute: int, redis_url: str | None = None) -> None:
        self.limit_per_minute = max(1, limit_per_minute)
        self._redis_url = redis_url or os.getenv("DEUS_OCULUS_REDIS_URL", "")
        self._client: Any = None
        if self._redis_url:
            try:
                import redis
                self._client = redis.from_url(self._redis_url, decode_responses=False)
                self._client.ping()
            except Exception:
                self._client = None
        self._fallback = TenantRateLimiter(limit_per_minute)

    def allow(self, tenant_id: str) -> bool:
        if self._client is None:
            return self._fallback.allow(tenant_id)
        try:
            key = f"deus:ratelimit:{tenant_id}"
            now = time.time()
            pipe = self._client.pipeline()
            pipe.zremrangebyscore(key, 0, now - 60)
            pipe.zadd(key, {str(now): now})
            pipe.zcard(key)
            pipe.expire(key, 120)
            results = pipe.execute()
            allowed = (results[2] or 0) < self.limit_per_minute
            if not allowed:
                self._client.zrem(key, str(now))
            return allowed
        except Exception:
            return self._fallback.allow(tenant_id)

    def reset(self, tenant_id: str) -> None:
        if self._client:
            with contextlib.suppress(Exception):
                self._client.delete(f"deus:ratelimit:{tenant_id}")
