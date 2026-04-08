"""Tests for the structured logging module."""

from __future__ import annotations

import json
import logging

from deus_oculus.logging import (
    JSONFormatter,
    bind_request_context,
    configure_logging,
    get_logger,
    get_request_id,
)


class TestJSONFormatter:
    def test_produces_valid_json(self):
        formatter = JSONFormatter(datefmt="%Y-%m-%dT%H:%M:%S")
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="hello world",
            args=(),
            exc_info=None,
        )
        output = formatter.format(record)
        data = json.loads(output)
        assert data["level"] == "INFO"
        assert data["message"] == "hello world"
        assert "timestamp" in data

    def test_includes_extra_fields(self):
        formatter = JSONFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.WARNING,
            pathname="test.py",
            lineno=1,
            msg="alert",
            args=(),
            exc_info=None,
        )
        record.transaction_id = "txn-001"
        record.score = 0.85
        output = formatter.format(record)
        data = json.loads(output)
        assert data["extra"]["transaction_id"] == "txn-001"
        assert data["extra"]["score"] == 0.85


class TestBindRequestContext:
    def test_context_binding(self):
        with bind_request_context(request_id="r1", tenant_id="t1"):
            rid = get_request_id()
            assert rid == "r1"

    def test_context_cleanup(self):
        with bind_request_context(request_id="r1"):
            pass
        # After exiting, request_id should be gone / generate new UUID
        rid = get_request_id()
        assert rid != "r1"
        assert len(rid) == 36  # UUID format

    def test_nested_contexts(self):
        with bind_request_context(request_id="outer"):
            assert get_request_id() == "outer"
            with bind_request_context(request_id="inner"):
                assert get_request_id() == "inner"
            assert get_request_id() == "outer"


class TestGetLogger:
    def test_returns_named_logger(self):
        logger = get_logger("test.module")
        assert logger.name == "test.module"

    def test_logger_has_json_handler(self):
        logger = get_logger("test.json")
        # Root logger should have at least one handler with JSONFormatter
        root = logging.getLogger()
        json_handlers = [
            h for h in root.handlers
            if isinstance(h.formatter, JSONFormatter)
        ]
        assert len(json_handlers) >= 1
