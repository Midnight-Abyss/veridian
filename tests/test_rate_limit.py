"""Tests for the Redis-backed rate limiter."""

from __future__ import annotations

import time
from unittest.mock import MagicMock, patch

from deus_oculus.rate_limit import RedisRateLimiter, create_rate_limiter


class MockRedis:
    """Minimal Redis mock with sorted set operations."""

    def __init__(self) -> None:
        self._data: dict[str, dict[str, float]] = {}
        self._expiry: dict[str, int] = {}

    def pipeline(self, transaction: bool = True) -> "MockPipeline":
        return MockPipeline(self)

    def zrem(self, key: str, member: str) -> int:
        if key in self._data and member in self._data[key]:
            del self._data[key][member]
            return 1
        return 0

    def zremrangebyscore(self, key: str, min_score: str, max_score: float) -> int:
        if key not in self._data:
            return 0
        to_remove = [m for m, s in self._data[key].items() if s <= max_score]
        for m in to_remove:
            del self._data[key][m]
        return len(to_remove)

    def zcard(self, key: str) -> int:
        return len(self._data.get(key, {}))

    def zadd(self, key: str, mapping: dict[str, float]) -> int:
        if key not in self._data:
            self._data[key] = {}
        self._data[key].update(mapping)
        return len(mapping)

    def expire(self, key: str, seconds: int) -> bool:
        self._expiry[key] = seconds
        return True

    def ping(self) -> bool:
        return True


class MockPipeline:
    def __init__(self, redis: MockRedis) -> None:
        self._redis = redis
        self._commands: list[tuple[str, tuple]] = []

    def zremrangebyscore(self, key: str, min_s: str, max_s: float) -> "MockPipeline":
        self._commands.append(("zremrangebyscore", (key, min_s, max_s)))
        return self

    def zcard(self, key: str) -> "MockPipeline":
        self._commands.append(("zcard", (key,)))
        return self

    def zadd(self, key: str, mapping: dict[str, float]) -> "MockPipeline":
        self._commands.append(("zadd", (key, mapping)))
        return self

    def expire(self, key: str, seconds: int) -> "MockPipeline":
        self._commands.append(("expire", (key, seconds)))
        return self

    def execute(self) -> list:
        results = []
        for cmd, args in self._commands:
            result = getattr(self._redis, cmd)(*args)
            results.append(result)
        self._commands.clear()
        return results


class TestRedisRateLimiter:
    def test_allow_under_limit(self):
        redis = MockRedis()
        limiter = RedisRateLimiter(limit_per_minute=10, redis_client=redis)
        assert limiter.allow("t1") is True

    def test_block_over_limit(self):
        redis = MockRedis()
        limiter = RedisRateLimiter(limit_per_minute=3, redis_client=redis)
        for _ in range(3):
            assert limiter.allow("t1") is True
        assert limiter.allow("t1") is False

    def test_tenant_isolation(self):
        redis = MockRedis()
        limiter = RedisRateLimiter(limit_per_minute=2, redis_client=redis)
        assert limiter.allow("t1") is True
        assert limiter.allow("t1") is True
        assert limiter.allow("t1") is False
        # Different tenant should still be allowed
        assert limiter.allow("t2") is True

    def test_remaining_count(self):
        redis = MockRedis()
        limiter = RedisRateLimiter(limit_per_minute=5, redis_client=redis)
        limiter.allow("t1")
        limiter.allow("t1")
        remaining = limiter.get_remaining("t1")
        assert remaining == 3

    def test_fail_open_on_error(self):
        """Rate limiter should allow requests if Redis errors."""
        redis = MagicMock()
        pipe = MagicMock()
        pipe.execute.side_effect = ConnectionError("Redis down")
        redis.pipeline.return_value = pipe
        limiter = RedisRateLimiter(limit_per_minute=5, redis_client=redis)
        # Should fail open
        assert limiter.allow("t1") is True


class TestCreateRateLimiter:
    def test_no_redis_url_returns_inmemory(self):
        limiter = create_rate_limiter(limit_per_minute=100, redis_url="")
        from deus_oculus.middleware import TenantRateLimiter
        assert isinstance(limiter, TenantRateLimiter)

    def test_invalid_redis_url_falls_back(self):
        # Even with a URL, if redis can't connect, should fall back
        limiter = create_rate_limiter(
            limit_per_minute=100,
            redis_url="redis://nonexistent:6379/0",
        )
        from deus_oculus.middleware import TenantRateLimiter
        assert isinstance(limiter, TenantRateLimiter)
