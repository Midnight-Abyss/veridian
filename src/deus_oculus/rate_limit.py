"""Redis-backed rate limiter for horizontal scaling.

Replaces the in-memory TenantRateLimiter when Redis is available.
Uses a sliding-window counter via Redis MULTI/EXEC for atomicity.

Usage:
    from deus_oculus.rate_limit import create_rate_limiter

    limiter = create_rate_limiter(
        limit_per_minute=120,
        redis_url="redis://localhost:6379/0",
    )
    if not limiter.allow("tenant-1"):
        # rate limited
"""

from __future__ import annotations

import logging
import time
from typing import Any

logger = logging.getLogger(__name__)


class RedisRateLimiter:
    """Sliding-window rate limiter backed by Redis sorted sets.

    Each tenant has a sorted set keyed by `rl:{tenant_id}`.
    Members are unique request IDs (timestamps), scored by their timestamp.
    On each `allow()` call:
    1. Remove entries older than the window (ZREMRANGEBYSCORE)
    2. Count current entries (ZCARD)
    3. If under limit, add the new entry (ZADD)
    4. Set key expiry to window_seconds + 1 (for cleanup)

    All operations run in a PIPELINE for atomicity and performance.
    """

    def __init__(
        self,
        limit_per_minute: int,
        redis_client: Any,
        key_prefix: str = "rl",
        window_seconds: int = 60,
    ) -> None:
        self.limit_per_minute = max(1, limit_per_minute)
        self._redis = redis_client
        self._prefix = key_prefix
        self._window = window_seconds

    def _key(self, tenant_id: str) -> str:
        return f"{self._prefix}:{tenant_id}"

    def allow(self, tenant_id: str) -> bool:
        """Check if the tenant is within rate limits. Returns True if allowed."""
        now = time.time()
        window_start = now - self._window
        key = self._key(tenant_id)

        pipe = self._redis.pipeline(transaction=True)
        try:
            # Remove expired entries
            pipe.zremrangebyscore(key, "-inf", window_start)
            # Count current window
            pipe.zcard(key)
            # Add current request (score = timestamp, member = unique timestamp)
            pipe.zadd(key, {str(now): now})
            # Auto-expire the key
            pipe.expire(key, self._window + 1)
            results = pipe.execute()
        except Exception as exc:
            logger.warning("redis_rate_limit_error", extra={"error": str(exc), "tenant_id": tenant_id})
            return True  # Fail open — don't block requests if Redis is down

        current_count = results[1]  # ZCARD result
        if current_count >= self.limit_per_minute:
            # Over limit — remove the entry we just added
            try:
                self._redis.zrem(key, str(now))
            except Exception:
                pass
            return False

        return True

    def get_remaining(self, tenant_id: str) -> int:
        """Return how many requests remain in the current window."""
        now = time.time()
        window_start = now - self._window
        key = self._key(tenant_id)

        try:
            pipe = self._redis.pipeline(transaction=True)
            pipe.zremrangebyscore(key, "-inf", window_start)
            pipe.zcard(key)
            results = pipe.execute()
            current_count = results[1]
            return max(0, self.limit_per_minute - current_count)
        except Exception:
            return self.limit_per_minute  # Fail open


class RateLimiterProtocol:
    """Protocol for rate limiters — both in-memory and Redis implement this."""

    def allow(self, tenant_id: str) -> bool:
        raise NotImplementedError


def create_rate_limiter(
    limit_per_minute: int,
    redis_url: str = "",
) -> Any:
    """Factory that returns a Redis rate limiter if redis_url is set,
    otherwise falls back to the in-memory TenantRateLimiter.
    """
    if redis_url:
        try:
            import redis  # type: ignore[import-untyped]
            client = redis.Redis.from_url(redis_url, decode_responses=True)
            client.ping()
            logger.info("redis_rate_limiter_connected", extra={"url": redis_url})
            return RedisRateLimiter(
                limit_per_minute=limit_per_minute,
                redis_client=client,
            )
        except ImportError:
            logger.warning("redis package not installed, falling back to in-memory rate limiter")
        except Exception as exc:
            logger.warning("redis_connection_failed", extra={"error": str(exc), "url": redis_url})

    # Fallback to in-memory
    from .middleware import TenantRateLimiter
    return TenantRateLimiter(limit_per_minute)
