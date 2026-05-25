"""Structured logging for Deus Oculus.

Provides JSON-formatted logging with correlation IDs, tenant context,
and request tracing. All log output is machine-parseable for ingestion
by CloudWatch, Datadog, ELK, etc.

Usage:
    from deus_oculus.logging import get_logger, bind_request_context

    logger = get_logger(__name__)
    logger.info("decision_evaluated", transaction_id="txn-001", score=0.85)

    # Per-request context binding
    with bind_request_context(request_id="abc", tenant_id="t1"):
        logger.info("processing")  # automatically includes request_id and tenant_id
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import uuid
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Generator

# ---------------------------------------------------------------------------
# Thread-local context for per-request data (request_id, tenant_id, etc.)
# ---------------------------------------------------------------------------

_context = threading.local()


def _get_context() -> dict[str, Any]:
    if not hasattr(_context, "data"):
        _context.data = {}
    from typing import cast

    return cast("dict[str, Any]", _context.data)


@contextmanager
def bind_request_context(**kwargs: Any) -> Generator[None, None, None]:
    """Bind key-value pairs to the current thread's log context.

    Automatically cleaned up when the context manager exits.
    """
    ctx = _get_context()
    old = dict(ctx)
    ctx.update(kwargs)
    try:
        yield
    finally:
        _context.data = old


def get_request_id() -> str:
    """Return the current request_id or generate a new one."""
    ctx = _get_context()
    from typing import cast

    return cast("str", ctx.get("request_id", str(uuid.uuid4())))


# ---------------------------------------------------------------------------
# JSON Formatter
# ---------------------------------------------------------------------------


class JSONFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects.

    Output includes:
    - timestamp (ISO 8601)
    - level
    - logger name
    - message
    - thread-local context (request_id, tenant_id, etc.)
    - any extra kwargs passed via logger.info("msg", extra={...})
    """

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        # Merge thread-local context
        ctx = _get_context()
        if ctx:
            entry["context"] = dict(ctx)

        # Merge extra attributes (skip standard LogRecord fields)
        _standard = {
            "name",
            "msg",
            "args",
            "created",
            "relativeCreated",
            "exc_info",
            "exc_text",
            "stack_info",
            "lineno",
            "funcName",
            "filename",
            "module",
            "pathname",
            "thread",
            "threadName",
            "processName",
            "process",
            "levelname",
            "levelno",
            "message",
            "msecs",
            "taskName",
        }
        extras = {k: v for k, v in record.__dict__.items() if k not in _standard and not k.startswith("_")}
        if extras:
            entry["extra"] = extras

        # Include exception info if present
        if record.exc_info and record.exc_info[1]:
            entry["exception"] = self.formatException(record.exc_info)

        return json.dumps(entry, default=str)


# ---------------------------------------------------------------------------
# Logger Setup
# ---------------------------------------------------------------------------

_configured = False


def configure_logging(level: str = "INFO") -> None:
    """Configure the root logger with JSON output to stderr.

    Safe to call multiple times — only configures once.
    """
    global _configured
    if _configured:
        return
    _configured = True

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JSONFormatter(datefmt="%Y-%m-%dT%H:%M:%S"))
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    root.addHandler(handler)

    # Suppress noisy stdlib loggers
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Return a named logger. Configures JSON logging on first call."""
    configure_logging()
    return logging.getLogger(name)
