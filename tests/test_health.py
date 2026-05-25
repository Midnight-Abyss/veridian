"""Tests for the health check module."""

from __future__ import annotations

from unittest.mock import MagicMock

from deus_oculus.health import ComponentCheck, HealthChecker, HealthStatus


class TestHealthChecker:
    def test_liveness_always_ok(self):
        checker = HealthChecker(version="1.0.0")
        status = checker.liveness()
        assert status.status == "ok"
        assert status.version == "1.0.0"

    def test_readiness_no_repo(self):
        checker = HealthChecker()
        status = checker.readiness()
        assert status.status == "ready"

    def test_readiness_db_up(self):
        repo = MagicMock()
        repo.ping.return_value = True
        checker = HealthChecker(repo=repo)
        status = checker.readiness()
        assert status.status == "ready"
        assert any(c.name == "database" and c.status == "ok" for c in status.checks)

    def test_readiness_db_down(self):
        repo = MagicMock()
        repo.ping.return_value = False
        checker = HealthChecker(repo=repo)
        status = checker.readiness()
        assert status.status == "unavailable"
        assert any(c.name == "database" and c.status == "unavailable" for c in status.checks)

    def test_readiness_db_exception(self):
        repo = MagicMock()
        repo.ping.side_effect = ConnectionError("down")
        checker = HealthChecker(repo=repo)
        status = checker.readiness()
        assert status.status == "unavailable"

    def test_uptime_increases(self):
        import time

        checker = HealthChecker()
        time.sleep(0.01)
        assert checker.uptime() > 0

    def test_to_dict_format(self):
        status = HealthStatus(
            status="ready",
            version="0.3.0",
            uptime_seconds=123.4,
            checks=[ComponentCheck(name="db", status="ok", latency_ms=1.5)],
        )
        d = status.to_dict()
        assert d["status"] == "ready"
        assert d["version"] == "0.3.0"
        assert d["checks"]["db"]["status"] == "ok"
        assert d["checks"]["db"]["latencyMs"] == 1.5
