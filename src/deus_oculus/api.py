"""HTTP API service for Deus Oculus decisioning.

Production-oriented baseline features:
- health and readiness endpoints
- JWT-authenticated decision endpoints (legacy API-key optional)
- pluggable repository backends (SQLite + PostgreSQL)
- tenant-aware idempotency by (tenant_id, transaction_id)
- decision and audit retrieval endpoints
- in-memory per-tenant rate limiting
- Prometheus-style metrics endpoint
"""

from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import hmac
import json
import os
import sqlite3
import threading
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import parse_qs, urlparse

from .engine import evaluate_transaction

OPENAPI_SPEC_PATH = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.json"
DECISION_REQUEST_CONTRACT_PATH = Path(__file__).resolve().parents[2] / "contracts" / "decision-envelope.schema.json"


def _read_openapi_spec_bytes() -> bytes:
    if not DECISION_REQUEST_CONTRACT_PATH.exists():
        raise FileNotFoundError(f"missing decision request contract: {DECISION_REQUEST_CONTRACT_PATH}")
    return OPENAPI_SPEC_PATH.read_bytes()


class DecisionThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


@dataclass(frozen=True)
class ServiceConfig:
    host: str = "0.0.0.0"
    port: int = 8080
    db_path: str = "deus_oculus.db"
    db_backend: str = "sqlite"
    db_url: str = ""
    default_ai_enforcement: bool = False
    rate_limit_per_minute: int = 120
    jwt_secret: str = "dev-jwt-secret"
    jwt_issuer: str = "deus-oculus"
    jwt_audience: str = "deus-oculus-api"
    allowed_tenants: tuple[str, ...] = ()
    allowed_scopes: tuple[str, ...] = ()
    allow_audit_read: bool = True
    enable_legacy_api_key: bool = False
    api_key: str = ""
    legacy_api_key_header: str = "X-API-Key"
    legacy_api_key_allowed_tenants: tuple[str, ...] = ()
    legacy_api_key_allowed_scopes: tuple[str, ...] = ()
    legacy_api_key_allowed_endpoints: tuple[str, ...] = ()
    max_request_bytes: int = 1_048_576
    max_batch_items: int = 100


@dataclass(frozen=True)
class AuthContext:
    subject: str
    scopes: set[str]
    tenants: set[str]
    allowed_endpoints: set[str] | None = None


class Repository(Protocol):
    def ping(self) -> bool: ...
    def get_by_transaction_id(self, tenant_id: str, transaction_id: str) -> dict[str, Any] | None: ...
    def list_recent(self, tenant_id: str, limit: int = 20) -> list[dict[str, Any]]: ...
    def list_recent_audit(self, tenant_id: str, limit: int = 50) -> list[dict[str, Any]]: ...
    def add_audit_event(self, tenant_id: str, event_type: str, details: dict[str, Any], transaction_id: str | None = None) -> None: ...
    def save_decision(self, tenant_id: str, transaction_id: str, request_payload: dict[str, Any], response_payload: dict[str, Any]) -> None: ...


class RepositoryError(RuntimeError):
    """Base repository error."""


class RepositoryUnavailableError(RepositoryError):
    """Repository is unavailable or not ready."""


class RepositoryTransientError(RepositoryError):
    """Transient repository error; callers may retry."""


class RepositoryPersistenceError(RepositoryError):
    """Persistent repository write or read failure."""


class RepositoryConflictError(RepositoryPersistenceError):
    """Concurrent idempotent write conflict."""

    def __init__(self, message: str, existing_response: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.existing_response = existing_response


_IDEMPOTENT_REPLAY_ATTEMPTS = 5
_IDEMPOTENT_REPLAY_DELAY_S = 0.02


def _decision_saved_audit_details(response_payload: dict[str, Any]) -> dict[str, Any]:
    """Build the audit payload for a persisted decision.

    Repository implementations use this before starting the write so the
    decision row and its corresponding ``decision.saved`` audit event share one
    deterministic payload and can be committed atomically.
    """

    return {
        "finalDecision": response_payload["finalDecision"],
        "deterministicDecision": response_payload["deterministicDecision"],
        "artifactHash": response_payload["audit"]["artifactHash"],
    }


class SQLiteDecisionRepository:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def ping(self) -> bool:
        try:
            with self._connect() as conn:
                conn.execute("SELECT 1")
            return True
        except sqlite3.Error:
            return False

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL,
                    transaction_id TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    deterministic_decision TEXT NOT NULL,
                    final_decision TEXT NOT NULL,
                    artifact_hash TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(tenant_id, transaction_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL,
                    transaction_id TEXT,
                    event_type TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.commit()

    def _existing_response(self, conn: sqlite3.Connection, tenant_id: str, transaction_id: str) -> dict[str, Any] | None:
        row = conn.execute(
            "SELECT response_json FROM decisions WHERE tenant_id = ? AND transaction_id = ?",
            (tenant_id, transaction_id),
        ).fetchone()
        return None if not row else json.loads(row["response_json"])

    def _classify_sqlite_error(self, exc: sqlite3.Error, *, operation: str) -> RepositoryError:
        message = str(exc).lower()
        if isinstance(exc, sqlite3.IntegrityError):
            return RepositoryPersistenceError(f"{operation} failed")
        if "locked" in message or "busy" in message:
            return RepositoryTransientError(f"{operation} temporarily unavailable")
        if isinstance(exc, sqlite3.OperationalError):
            return RepositoryUnavailableError(f"{operation} unavailable")
        return RepositoryPersistenceError(f"{operation} failed")

    def get_by_transaction_id(self, tenant_id: str, transaction_id: str) -> dict[str, Any] | None:
        try:
            with self._connect() as conn:
                return self._existing_response(conn, tenant_id, transaction_id)
        except sqlite3.Error as exc:
            raise self._classify_sqlite_error(exc, operation="decision lookup") from exc

    def list_recent(self, tenant_id: str, limit: int = 20) -> list[dict[str, Any]]:
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT transaction_id, deterministic_decision, final_decision, artifact_hash, created_at
                    FROM decisions WHERE tenant_id = ? ORDER BY id DESC LIMIT ?
                    """,
                    (tenant_id, limit),
                ).fetchall()
            return [dict(row) for row in rows]
        except sqlite3.Error as exc:
            raise self._classify_sqlite_error(exc, operation="decision list") from exc

    def list_recent_audit(self, tenant_id: str, limit: int = 50) -> list[dict[str, Any]]:
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT transaction_id, event_type, details_json, created_at
                    FROM audit_events WHERE tenant_id = ? ORDER BY id DESC LIMIT ?
                    """,
                    (tenant_id, limit),
                ).fetchall()
        except sqlite3.Error as exc:
            raise self._classify_sqlite_error(exc, operation="audit list") from exc
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["details"] = json.loads(item.pop("details_json"))
            items.append(item)
        return items

    def _insert_audit_event(self, conn: sqlite3.Connection, tenant_id: str, event_type: str, details: dict[str, Any], transaction_id: str | None = None) -> None:
        conn.execute(
            "INSERT INTO audit_events (tenant_id, transaction_id, event_type, details_json) VALUES (?, ?, ?, ?)",
            (tenant_id, transaction_id, event_type, json.dumps(details, sort_keys=True)),
        )

    def add_audit_event(self, tenant_id: str, event_type: str, details: dict[str, Any], transaction_id: str | None = None) -> None:
        try:
            with self._connect() as conn:
                self._insert_audit_event(conn, tenant_id, event_type, details, transaction_id)
                conn.commit()
        except sqlite3.Error as exc:
            raise self._classify_sqlite_error(exc, operation="audit write") from exc

    def save_decision(self, tenant_id: str, transaction_id: str, request_payload: dict[str, Any], response_payload: dict[str, Any]) -> None:
        audit_details = _decision_saved_audit_details(response_payload)
        try:
            with self._connect() as conn:
                try:
                    # Persist the decision row and its saved-audit event in the same
                    # transaction so callers never observe a committed decision with
                    # an unknown audit outcome.
                    inserted = conn.execute(
                        """
                        INSERT OR IGNORE INTO decisions (
                            tenant_id, transaction_id, request_json, response_json,
                            deterministic_decision, final_decision, artifact_hash
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            tenant_id,
                            transaction_id,
                            json.dumps(request_payload, sort_keys=True),
                            json.dumps(response_payload, sort_keys=True),
                            response_payload["deterministicDecision"],
                            response_payload["finalDecision"],
                            response_payload["audit"]["artifactHash"],
                        ),
                    )
                    if inserted.rowcount == 0:
                        existing = self._existing_response(conn, tenant_id, transaction_id)
                        conn.rollback()
                        raise RepositoryConflictError(
                            "decision already exists",
                            existing_response=existing,
                        )
                    self._insert_audit_event(
                        conn,
                        tenant_id=tenant_id,
                        transaction_id=transaction_id,
                        event_type="decision.saved",
                        details=audit_details,
                    )
                    conn.commit()
                except sqlite3.Error as exc:
                    conn.rollback()
                    raise self._classify_sqlite_error(exc, operation="decision write") from exc
        except RepositoryError:
            raise


class PostgresDecisionRepository:
    """PostgreSQL repository backend.

    Requires psycopg package at runtime when selected.
    """

    def __init__(self, db_url: str) -> None:
        try:
            import psycopg  # type: ignore
        except Exception as exc:
            raise RuntimeError("psycopg is required for postgres backend") from exc
        self._psycopg = psycopg
        self.db_url = db_url
        self._init_db()

    def _connect(self):
        return self._psycopg.connect(self.db_url)

    def ping(self) -> bool:
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
            return True
        except Exception:
            return False

    def _init_db(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS decisions (
                        id BIGSERIAL PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        transaction_id TEXT NOT NULL,
                        request_json JSONB NOT NULL,
                        response_json JSONB NOT NULL,
                        deterministic_decision TEXT NOT NULL,
                        final_decision TEXT NOT NULL,
                        artifact_hash TEXT NOT NULL,
                        created_at TIMESTAMPTZ DEFAULT NOW(),
                        UNIQUE(tenant_id, transaction_id)
                    )
                    """
                )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS audit_events (
                        id BIGSERIAL PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        transaction_id TEXT,
                        event_type TEXT NOT NULL,
                        details_json JSONB NOT NULL,
                        created_at TIMESTAMPTZ DEFAULT NOW()
                    )
                    """
                )
            conn.commit()

    def _classify_postgres_error(self, exc: Exception, *, operation: str) -> RepositoryError:
        sqlstate = getattr(exc, "sqlstate", None)
        if sqlstate in {"23505"}:
            return RepositoryPersistenceError(f"{operation} failed")
        if sqlstate in {"40001", "40P01", "55P03", "57P01", "53300"}:
            return RepositoryTransientError(f"{operation} temporarily unavailable")
        if sqlstate and sqlstate.startswith("08"):
            return RepositoryUnavailableError(f"{operation} unavailable")
        return RepositoryPersistenceError(f"{operation} failed")

    def _existing_response(self, conn, tenant_id: str, transaction_id: str) -> dict[str, Any] | None:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT response_json FROM decisions WHERE tenant_id = %s AND transaction_id = %s",
                (tenant_id, transaction_id),
            )
            row = cur.fetchone()
        return None if not row else row[0]

    def get_by_transaction_id(self, tenant_id: str, transaction_id: str) -> dict[str, Any] | None:
        try:
            with self._connect() as conn:
                return self._existing_response(conn, tenant_id, transaction_id)
        except Exception as exc:
            raise self._classify_postgres_error(exc, operation="decision lookup") from exc

    def list_recent(self, tenant_id: str, limit: int = 20) -> list[dict[str, Any]]:
        try:
            with self._connect() as conn:
                with conn.cursor(row_factory=self._psycopg.rows.dict_row) as cur:
                    cur.execute(
                        """
                        SELECT transaction_id, deterministic_decision, final_decision, artifact_hash, created_at
                        FROM decisions WHERE tenant_id = %s ORDER BY id DESC LIMIT %s
                        """,
                        (tenant_id, limit),
                    )
                    rows = cur.fetchall()
            return [dict(row) for row in rows]
        except Exception as exc:
            raise self._classify_postgres_error(exc, operation="decision list") from exc

    def list_recent_audit(self, tenant_id: str, limit: int = 50) -> list[dict[str, Any]]:
        try:
            with self._connect() as conn:
                with conn.cursor(row_factory=self._psycopg.rows.dict_row) as cur:
                    cur.execute(
                        """
                        SELECT transaction_id, event_type, details_json, created_at
                        FROM audit_events WHERE tenant_id = %s ORDER BY id DESC LIMIT %s
                        """,
                        (tenant_id, limit),
                    )
                    rows = cur.fetchall()
        except Exception as exc:
            raise self._classify_postgres_error(exc, operation="audit list") from exc
        out: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["details"] = item.pop("details_json")
            out.append(item)
        return out

    def _insert_audit_event(self, conn, tenant_id: str, event_type: str, details: dict[str, Any], transaction_id: str | None = None) -> None:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO audit_events (tenant_id, transaction_id, event_type, details_json) VALUES (%s, %s, %s, %s)",
                (tenant_id, transaction_id, event_type, json.dumps(details, sort_keys=True)),
            )

    def add_audit_event(self, tenant_id: str, event_type: str, details: dict[str, Any], transaction_id: str | None = None) -> None:
        try:
            with self._connect() as conn:
                self._insert_audit_event(conn, tenant_id, event_type, details, transaction_id)
                conn.commit()
        except Exception as exc:
            raise self._classify_postgres_error(exc, operation="audit write") from exc

    def save_decision(self, tenant_id: str, transaction_id: str, request_payload: dict[str, Any], response_payload: dict[str, Any]) -> None:
        audit_details = _decision_saved_audit_details(response_payload)
        try:
            with self._connect() as conn:
                try:
                    # Keep the decision row and the decision.saved audit event in one
                    # transaction so audit visibility is deterministic for callers.
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO decisions (
                                tenant_id, transaction_id, request_json, response_json,
                                deterministic_decision, final_decision, artifact_hash
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (tenant_id, transaction_id) DO NOTHING
                            RETURNING id
                            """,
                            (
                                tenant_id,
                                transaction_id,
                                json.dumps(request_payload, sort_keys=True),
                                json.dumps(response_payload, sort_keys=True),
                                response_payload["deterministicDecision"],
                                response_payload["finalDecision"],
                                response_payload["audit"]["artifactHash"],
                            ),
                        )
                        inserted = cur.fetchone()
                    if inserted is None:
                        existing = self._existing_response(conn, tenant_id, transaction_id)
                        conn.rollback()
                        raise RepositoryConflictError(
                            "decision already exists",
                            existing_response=existing,
                        )
                    self._insert_audit_event(
                        conn,
                        tenant_id=tenant_id,
                        transaction_id=transaction_id,
                        event_type="decision.saved",
                        details=audit_details,
                    )
                    conn.commit()
                except RepositoryConflictError:
                    raise
                except Exception as exc:
                    conn.rollback()
                    raise self._classify_postgres_error(exc, operation="decision write") from exc
        except RepositoryError:
            raise


def create_repository(config: ServiceConfig) -> Repository:
    if config.db_backend == "sqlite":
        return SQLiteDecisionRepository(config.db_path)
    if config.db_backend == "postgres":
        if not config.db_url:
            raise RuntimeError("db_url is required for postgres backend")
        return PostgresDecisionRepository(config.db_url)
    raise RuntimeError(f"unsupported db backend: {config.db_backend}")


@dataclass
class _TenantRateWindow:
    events: deque[float]
    last_seen_at: float


class TenantRateLimiter:
    """Thread-safe per-tenant sliding-window limiter.

    ``_tenant_windows`` is shared across handler threads, so the prune/check/
    append flow must execute under one lock. Helper methods also take the same
    re-entrant lock so future callers cannot accidentally bypass the
    synchronization contract.
    """

    def __init__(self, limit_per_minute: int) -> None:
        self.limit_per_minute = max(1, limit_per_minute)
        self._states_lock = threading.RLock()
        self._tenant_windows: dict[str, _TenantRateWindow] = {}

    def _prune_stale_windows(self, threshold: float) -> None:
        with self._states_lock:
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
        with self._states_lock:
            return self._allow_locked(tenant_id, now=now, threshold=threshold)

    def _allow_locked(self, tenant_id: str, *, now: float, threshold: float) -> bool:
        with self._states_lock:
            window = self._tenant_windows.setdefault(
                tenant_id,
                _TenantRateWindow(events=deque(), last_seen_at=now),
            )
            self._refresh_window(window, now=now, threshold=threshold)
            if len(window.events) >= self.limit_per_minute:
                self._prune_stale_windows(threshold)
                return False
            window.events.append(now)
            self._prune_stale_windows(threshold)
            return True

    def _refresh_window(self, window: _TenantRateWindow, *, now: float, threshold: float) -> None:
        with self._states_lock:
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
        for (method, path), value in sorted(duration_sum_seconds.items()):
            lines.append(f'deus_oculus_http_request_duration_seconds_sum{{method="{method}",path="{path}"}} {value:.6f}')

        lines += [
            "# HELP deus_oculus_http_request_duration_seconds_count Count of request durations",
            "# TYPE deus_oculus_http_request_duration_seconds_count counter",
        ]
        for (method, path), value in sorted(duration_count.items()):
            lines.append(f'deus_oculus_http_request_duration_seconds_count{{method="{method}",path="{path}"}} {value}')
        return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class HandlerSharedState:
    """Shared mutable server state for threaded handlers.

    Add new caches or counters here so their synchronization strategy is
    explicit and reviewable in one place.
    """

    rate_limiter: TenantRateLimiter
    metrics: InMemoryMetrics


def _clone_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a detached payload so per-request mutation never leaks across threads."""

    return copy.deepcopy(payload)


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def _split_csv_items(raw_value: str) -> tuple[str, ...]:
    items = [part.strip() for part in raw_value.replace(";", ",").split(",")]
    return tuple(item for item in items if item)


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _configured_allowed_scopes(config: ServiceConfig) -> set[str]:
    allowed = set(config.allowed_scopes)
    if not config.allow_audit_read:
        allowed.discard("audit:read")
    return allowed


def _configured_allowed_tenants(config: ServiceConfig) -> set[str]:
    return set(config.allowed_tenants)


def _normalized_legacy_endpoint_restrictions(config: ServiceConfig) -> set[str]:
    return {item.strip() for item in config.legacy_api_key_allowed_endpoints if item.strip()}


def _apply_auth_constraints(ctx: AuthContext, config: ServiceConfig) -> AuthContext:
    scopes = set(ctx.scopes)
    tenants = set(ctx.tenants)

    configured_scopes = _configured_allowed_scopes(config)
    if configured_scopes:
        scopes &= configured_scopes

    configured_tenants = _configured_allowed_tenants(config)
    if configured_tenants:
        tenants &= configured_tenants

    return AuthContext(
        subject=ctx.subject,
        scopes=scopes,
        tenants=tenants,
        allowed_endpoints=None if ctx.allowed_endpoints is None else set(ctx.allowed_endpoints),
    )


def _legacy_auth_context(config: ServiceConfig) -> AuthContext | None:
    if not config.enable_legacy_api_key:
        return None

    scopes = set(config.legacy_api_key_allowed_scopes or config.allowed_scopes)
    if not config.allow_audit_read:
        scopes.discard("audit:read")
    tenants = set(config.legacy_api_key_allowed_tenants or config.allowed_tenants)
    allowed_endpoints = _normalized_legacy_endpoint_restrictions(config)
    if not config.api_key or not scopes or not tenants:
        raise RuntimeError(
            "legacy API key auth requires api_key, legacy_api_key_allowed_scopes, and legacy_api_key_allowed_tenants to be configured"
        )

    return AuthContext(
        subject="legacy-api-key",
        scopes=scopes,
        tenants=tenants,
        allowed_endpoints=allowed_endpoints or None,
    )


def _validate_service_config(config: ServiceConfig) -> None:
    if any(item == "*" for item in config.allowed_scopes):
        raise RuntimeError("allowed_scopes must enumerate concrete scopes; wildcard '*' is not permitted")
    if any(item == "*" for item in config.allowed_tenants):
        raise RuntimeError("allowed_tenants must enumerate concrete tenants; wildcard '*' is not permitted")
    if any(item == "*" for item in config.legacy_api_key_allowed_scopes):
        raise RuntimeError("legacy_api_key_allowed_scopes must enumerate concrete scopes; wildcard '*' is not permitted")
    if any(item == "*" for item in config.legacy_api_key_allowed_tenants):
        raise RuntimeError("legacy_api_key_allowed_tenants must enumerate concrete tenants; wildcard '*' is not permitted")
    if config.legacy_api_key_header.lower() == "authorization":
        raise RuntimeError("legacy_api_key_header must not reuse the Authorization header")
    valid_legacy_endpoints = {
        "GET /v1/decisions",
        "GET /v1/decisions/recent",
        "GET /v1/audit/recent",
        "POST /v1/decisions",
        "POST /v1/decisions/batch",
    }
    invalid_legacy_endpoints = sorted(_normalized_legacy_endpoint_restrictions(config) - valid_legacy_endpoints)
    if invalid_legacy_endpoints:
        raise RuntimeError(
            "legacy_api_key_allowed_endpoints must enumerate supported protected endpoints exactly; "
            f"invalid values: {', '.join(invalid_legacy_endpoints)}"
        )
    _legacy_auth_context(config)


def _decode_jwt(token: str, config: ServiceConfig) -> AuthContext | None:
    try:
        header_b64, payload_b64, sig_b64 = token.split(".")
    except ValueError:
        return None

    try:
        header = json.loads(_b64url_decode(header_b64))
        payload = json.loads(_b64url_decode(payload_b64))
    except Exception:
        return None

    if header.get("alg") != "HS256":
        return None
    if "typ" in header and header.get("typ") != "JWT":
        return None

    signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
    expected_sig = hmac.new(config.jwt_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        provided_sig = _b64url_decode(sig_b64)
    except Exception:
        return None

    if not hmac.compare_digest(expected_sig, provided_sig):
        return None

    if payload.get("iss") != config.jwt_issuer:
        return None

    aud = payload.get("aud")
    if isinstance(aud, list):
        if config.jwt_audience not in aud:
            return None
    elif aud != config.jwt_audience:
        return None

    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or time.time() >= float(exp):
        return None

    subject = str(payload.get("sub", "unknown"))
    scopes: set[str] = set()
    if isinstance(payload.get("scope"), str):
        scopes |= {s for s in payload["scope"].split(" ") if s}
    if isinstance(payload.get("scopes"), list):
        scopes |= {str(s) for s in payload["scopes"]}

    tenants: set[str] = set()
    if isinstance(payload.get("tenant"), str):
        tenants.add(payload["tenant"])
    if isinstance(payload.get("tenants"), list):
        tenants |= {str(t) for t in payload["tenants"]}

    if not scopes or not tenants:
        return None

    return AuthContext(subject=subject, scopes=scopes, tenants=tenants, allowed_endpoints=None)


def _json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict[str, Any], request_id: str) -> None:
    encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(encoded)))
    handler.send_header("X-Request-Id", request_id)
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(encoded)


def make_handler(repo: Repository, config: ServiceConfig):
    shared_state = HandlerSharedState(
        rate_limiter=TenantRateLimiter(config.rate_limit_per_minute),
        metrics=InMemoryMetrics(),
    )

    class Handler(BaseHTTPRequestHandler):
        def _repo_error_response(
            self,
            method: str,
            path: str,
            request_id: str,
            start_time: float,
            exc: RepositoryError,
        ) -> None:
            if isinstance(exc, RepositoryTransientError):
                self._respond_error(method, path, HTTPStatus.SERVICE_UNAVAILABLE, "db_transient_error", str(exc), request_id, start_time)
                return
            if isinstance(exc, RepositoryUnavailableError):
                self._respond_error(method, path, HTTPStatus.SERVICE_UNAVAILABLE, "db_unavailable", str(exc), request_id, start_time)
                return
            self._respond_error(method, path, HTTPStatus.SERVICE_UNAVAILABLE, "persistence_failed", str(exc), request_id, start_time)

        def _existing_idempotent_response(
            self,
            tenant_id: str,
            transaction_id: str,
            method: str,
            path: str,
            request_id: str,
            start_time: float,
        ) -> tuple[dict[str, Any] | None, bool]:
            try:
                existing = repo.get_by_transaction_id(tenant_id, transaction_id)
            except RepositoryError as exc:
                self._repo_error_response(method, path, request_id, start_time, exc)
                return None, False
            if existing is None:
                return None, True
            existing = _clone_payload(existing)
            existing["idempotent"] = True
            return existing, True

        def _replay_idempotent_response(
            self,
            tenant_id: str,
            transaction_id: str,
            method: str,
            path: str,
            request_id: str,
            start_time: float,
            existing_response: dict[str, Any] | None = None,
        ) -> tuple[dict[str, Any] | None, bool]:
            if existing_response is not None:
                existing_response["idempotent"] = True
                return existing_response, True

            for attempt in range(_IDEMPOTENT_REPLAY_ATTEMPTS):
                existing, lookup_ok = self._existing_idempotent_response(
                    tenant_id,
                    transaction_id,
                    method,
                    path,
                    request_id,
                    start_time,
                )
                if not lookup_ok or existing is not None:
                    return existing, lookup_ok
                if attempt < _IDEMPOTENT_REPLAY_ATTEMPTS - 1:
                    time.sleep(_IDEMPOTENT_REPLAY_DELAY_S)
            return None, True

        def _replay_conflict_or_respond_unavailable(
            self,
            tenant_id: str,
            transaction_id: str,
            method: str,
            path: str,
            request_id: str,
            start_time: float,
            exc: RepositoryConflictError,
            *,
            respond_on_unresolved: bool = True,
        ) -> dict[str, Any] | None:
            existing_response = _clone_payload(exc.existing_response) if exc.existing_response is not None else None
            existing, lookup_ok = self._replay_idempotent_response(
                tenant_id,
                transaction_id,
                method,
                path,
                request_id,
                start_time,
                existing_response=existing_response,
            )
            if not lookup_ok:
                return None
            if existing is not None:
                return existing
            if respond_on_unresolved:
                self._respond_error(
                    method,
                    path,
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    "idempotency_conflict_unresolved",
                    "concurrent decision write could not be replayed",
                    request_id,
                    start_time,
                )
            return None

        def _request_id(self) -> str:
            return self.headers.get("X-Request-Id") or str(uuid.uuid4())

        def _record(self, method: str, path: str, status: int, start_time: float) -> None:
            shared_state.metrics.observe(method, path, status, time.time() - start_time)

        def _respond_json(self, method: str, path: str, status: int, payload: dict[str, Any], request_id: str, start_time: float) -> None:
            payload.setdefault("requestId", request_id)
            _json_response(self, status, payload, request_id)
            self._record(method, path, status, start_time)

        def _respond_error(self, method: str, path: str, status: int, code: str, message: str, request_id: str, start_time: float) -> None:
            self._respond_json(method, path, status, {"error": {"code": code, "message": message}}, request_id, start_time)

        def _authorize(self, request_id: str, method: str, path: str, start_time: float, required_scope: str) -> AuthContext | None:
            ctx: AuthContext | None = None
            endpoint = f"{method} {path}"

            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                token = auth.split(" ", 1)[1]
                ctx = _decode_jwt(token, config)

            legacy_ctx = _legacy_auth_context(config)
            if ctx is None and legacy_ctx is not None and self.headers.get(config.legacy_api_key_header, "") == config.api_key:
                ctx = legacy_ctx

            if ctx is not None:
                ctx = _apply_auth_constraints(ctx, config)

            if ctx is None:
                self._respond_error(
                    method,
                    path,
                    HTTPStatus.UNAUTHORIZED,
                    "unauthorized",
                    "missing or invalid bearer token (or legacy API key)",
                    request_id,
                    start_time,
                )
                return None

            if required_scope not in ctx.scopes:
                self._respond_error(method, path, HTTPStatus.FORBIDDEN, "forbidden", f"missing scope: {required_scope}", request_id, start_time)
                return None
            if ctx.allowed_endpoints is not None and endpoint not in ctx.allowed_endpoints:
                self._respond_error(
                    method,
                    path,
                    HTTPStatus.FORBIDDEN,
                    "endpoint_forbidden",
                    f"credential is not permitted for endpoint: {endpoint}",
                    request_id,
                    start_time,
                )
                return None
            return ctx

        def _tenant_id(self, ctx: AuthContext, request_id: str, method: str, path: str, start_time: float) -> str | None:
            tenant_id = self.headers.get("X-Tenant-Id", "").strip()
            if not tenant_id:
                self._respond_error(method, path, HTTPStatus.BAD_REQUEST, "tenant_required", "X-Tenant-Id header is required", request_id, start_time)
                return None
            if tenant_id not in ctx.tenants:
                self._respond_error(method, path, HTTPStatus.FORBIDDEN, "tenant_forbidden", "credential does not permit this tenant", request_id, start_time)
                return None
            return tenant_id

        def _rate_limit(self, tenant_id: str, request_id: str, method: str, path: str, start_time: float) -> bool:
            if not shared_state.rate_limiter.allow(tenant_id):
                self._respond_error(method, path, HTTPStatus.TOO_MANY_REQUESTS, "rate_limited", "tenant rate limit exceeded", request_id, start_time)
                return False
            return True

        def _read_json_body(self, method: str, path: str, request_id: str, start_time: float) -> dict[str, Any] | list[Any] | None:
            raw_content_length = self.headers.get("Content-Length", "")
            try:
                content_length = int(raw_content_length)
            except ValueError:
                self._respond_error(method, path, HTTPStatus.BAD_REQUEST, "invalid_content_length", "Content-Length must be an integer", request_id, start_time)
                return None

            if content_length < 0:
                self._respond_error(method, path, HTTPStatus.BAD_REQUEST, "invalid_content_length", "Content-Length must be non-negative", request_id, start_time)
                return None
            if content_length == 0:
                self._respond_error(method, path, HTTPStatus.BAD_REQUEST, "invalid_json", "request body must not be empty", request_id, start_time)
                return None
            if content_length > config.max_request_bytes:
                self._respond_error(method, path, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "payload_too_large", f"request body exceeds {config.max_request_bytes} bytes", request_id, start_time)
                return None

            raw_body = self.rfile.read(content_length)
            if len(raw_body) != content_length:
                self._respond_error(method, path, HTTPStatus.BAD_REQUEST, "invalid_content_length", "Content-Length does not match request body", request_id, start_time)
                return None

            try:
                return json.loads(raw_body.decode("utf-8"))
            except json.JSONDecodeError:
                self._respond_error(method, path, HTTPStatus.BAD_REQUEST, "invalid_json", "request body must be valid JSON", request_id, start_time)
                return None

        def do_GET(self) -> None:  # noqa: N802
            request_id = self._request_id()
            start = time.time()
            parsed = urlparse(self.path)

            if parsed.path == "/health":
                self._respond_json("GET", "/health", HTTPStatus.OK, {"status": "ok"}, request_id, start)
                return
            if parsed.path == "/ready":
                try:
                    is_ready = repo.ping()
                except RepositoryError:
                    is_ready = False
                if not is_ready:
                    self._respond_error("GET", "/ready", HTTPStatus.SERVICE_UNAVAILABLE, "db_unavailable", "database unavailable", request_id, start)
                    return
                self._respond_json("GET", "/ready", HTTPStatus.OK, {"status": "ready"}, request_id, start)
                return
            if parsed.path == "/metrics":
                body = shared_state.metrics.render_prometheus().encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/plain; version=0.0.4")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                self._record("GET", "/metrics", HTTPStatus.OK, start)
                return
            if parsed.path == "/openapi.json":
                try:
                    body = _read_openapi_spec_bytes()
                except OSError as exc:
                    self._respond_error("GET", "/openapi.json", HTTPStatus.INTERNAL_SERVER_ERROR, "openapi_unavailable", str(exc), request_id, start)
                    return
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                self._record("GET", "/openapi.json", HTTPStatus.OK, start)
                return

            if parsed.path == "/v1/decisions":
                ctx = self._authorize(request_id, "GET", "/v1/decisions", start, "decisions:read")
                if ctx is None:
                    return
                tenant_id = self._tenant_id(ctx, request_id, "GET", "/v1/decisions", start)
                if tenant_id is None or not self._rate_limit(tenant_id, request_id, "GET", "/v1/decisions", start):
                    return
                tx = parse_qs(parsed.query).get("transactionId", [""])[0]
                if not tx:
                    self._respond_error("GET", "/v1/decisions", HTTPStatus.BAD_REQUEST, "transaction_required", "transactionId query parameter is required", request_id, start)
                    return
                try:
                    existing = repo.get_by_transaction_id(tenant_id, tx)
                except RepositoryError as exc:
                    self._repo_error_response("GET", "/v1/decisions", request_id, start, exc)
                    return
                if existing is None:
                    self._respond_error("GET", "/v1/decisions", HTTPStatus.NOT_FOUND, "not_found", "decision not found", request_id, start)
                    return
                existing["idempotent"] = True
                self._respond_json("GET", "/v1/decisions", HTTPStatus.OK, existing, request_id, start)
                return

            if parsed.path == "/v1/decisions/recent":
                ctx = self._authorize(request_id, "GET", "/v1/decisions/recent", start, "decisions:read")
                if ctx is None:
                    return
                tenant_id = self._tenant_id(ctx, request_id, "GET", "/v1/decisions/recent", start)
                if tenant_id is None or not self._rate_limit(tenant_id, request_id, "GET", "/v1/decisions/recent", start):
                    return
                raw_limit = parse_qs(parsed.query).get("limit", ["20"])[0]
                try:
                    limit = max(1, min(100, int(raw_limit)))
                except ValueError:
                    self._respond_error("GET", "/v1/decisions/recent", HTTPStatus.BAD_REQUEST, "invalid_limit", "limit must be an integer", request_id, start)
                    return
                try:
                    items = repo.list_recent(tenant_id, limit)
                except RepositoryError as exc:
                    self._repo_error_response("GET", "/v1/decisions/recent", request_id, start, exc)
                    return
                self._respond_json("GET", "/v1/decisions/recent", HTTPStatus.OK, {"items": items}, request_id, start)
                return

            if parsed.path == "/v1/audit/recent":
                ctx = self._authorize(request_id, "GET", "/v1/audit/recent", start, "audit:read")
                if ctx is None:
                    return
                tenant_id = self._tenant_id(ctx, request_id, "GET", "/v1/audit/recent", start)
                if tenant_id is None or not self._rate_limit(tenant_id, request_id, "GET", "/v1/audit/recent", start):
                    return
                raw_limit = parse_qs(parsed.query).get("limit", ["50"])[0]
                try:
                    limit = max(1, min(200, int(raw_limit)))
                except ValueError:
                    self._respond_error("GET", "/v1/audit/recent", HTTPStatus.BAD_REQUEST, "invalid_limit", "limit must be an integer", request_id, start)
                    return
                try:
                    items = repo.list_recent_audit(tenant_id, limit)
                except RepositoryError as exc:
                    self._repo_error_response("GET", "/v1/audit/recent", request_id, start, exc)
                    return
                self._respond_json("GET", "/v1/audit/recent", HTTPStatus.OK, {"items": items}, request_id, start)
                return

            self._respond_error("GET", parsed.path or "unknown", HTTPStatus.NOT_FOUND, "not_found", "endpoint not found", request_id, start)

        def do_POST(self) -> None:  # noqa: N802
            request_id = self._request_id()
            start = time.time()
            if self.path not in {"/v1/decisions", "/v1/decisions/batch"}:
                self._respond_error("POST", self.path, HTTPStatus.NOT_FOUND, "not_found", "endpoint not found", request_id, start)
                return

            path_label = self.path
            ctx = self._authorize(request_id, "POST", path_label, start, "decisions:write")
            if ctx is None:
                return
            tenant_id = self._tenant_id(ctx, request_id, "POST", path_label, start)
            if tenant_id is None or not self._rate_limit(tenant_id, request_id, "POST", path_label, start):
                return

            content_type = self.headers.get("Content-Type", "")
            if "application/json" not in content_type.lower():
                self._respond_error(
                    "POST",
                    path_label,
                    HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                    "unsupported_media_type",
                    "Content-Type must be application/json",
                    request_id,
                    start,
                )
                return

            payload = self._read_json_body("POST", path_label, request_id, start)
            if payload is None:
                return

            ai_enforcement = self.headers.get("X-AI-Enforcement", "false").lower() == "true"
            if not ai_enforcement:
                ai_enforcement = config.default_ai_enforcement

            if self.path == "/v1/decisions":
                tx_id = payload.get("transactionId") if isinstance(payload, dict) else None
                if not isinstance(tx_id, str) or not tx_id:
                    self._respond_error("POST", "/v1/decisions", HTTPStatus.BAD_REQUEST, "transaction_required", "transactionId is required", request_id, start)
                    return
                existing, lookup_ok = self._existing_idempotent_response(tenant_id, tx_id, "POST", "/v1/decisions", request_id, start)
                if not lookup_ok:
                    return
                if existing is not None:
                    self._respond_json("POST", "/v1/decisions", HTTPStatus.OK, existing, request_id, start)
                    return
                try:
                    result = evaluate_transaction(payload, ai_enforcement=ai_enforcement)
                except ValueError as exc:
                    self._respond_error("POST", "/v1/decisions", HTTPStatus.BAD_REQUEST, "validation_error", str(exc), request_id, start)
                    return
                try:
                    repo.save_decision(
                        tenant_id,
                        tx_id,
                        _clone_payload(payload),
                        _clone_payload(result),
                    )
                except RepositoryConflictError as exc:
                    existing = self._replay_conflict_or_respond_unavailable(
                        tenant_id,
                        tx_id,
                        "POST",
                        "/v1/decisions",
                        request_id,
                        start,
                        exc,
                    )
                    if existing is None:
                        return
                    self._respond_json("POST", "/v1/decisions", HTTPStatus.OK, existing, request_id, start)
                    return
                except RepositoryError as exc:
                    self._repo_error_response("POST", "/v1/decisions", request_id, start, exc)
                    return
                response = _clone_payload(result)
                response["idempotent"] = False
                self._respond_json("POST", "/v1/decisions", HTTPStatus.OK, response, request_id, start)
                return

            if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
                self._respond_error("POST", "/v1/decisions/batch", HTTPStatus.BAD_REQUEST, "items_required", "request body must include an items array", request_id, start)
                return
            items = payload["items"]
            if not items:
                self._respond_error("POST", "/v1/decisions/batch", HTTPStatus.BAD_REQUEST, "items_required", "items array cannot be empty", request_id, start)
                return
            if len(items) > config.max_batch_items:
                self._respond_error(
                    "POST",
                    "/v1/decisions/batch",
                    HTTPStatus.BAD_REQUEST,
                    "batch_too_large",
                    f"max {config.max_batch_items} items per batch",
                    request_id,
                    start,
                )
                return

            out_items: list[dict[str, Any]] = []
            saved = failed = 0
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    out_items.append({"index": idx, "error": {"code": "invalid_item", "message": "item must be an object"}})
                    failed += 1
                    continue
                tx_id = item.get("transactionId")
                if not isinstance(tx_id, str) or not tx_id:
                    out_items.append({"index": idx, "error": {"code": "transaction_required", "message": "transactionId is required"}})
                    failed += 1
                    continue
                existing, lookup_ok = self._existing_idempotent_response(tenant_id, tx_id, "POST", "/v1/decisions/batch", request_id, start)
                if not lookup_ok:
                    return
                if existing is not None:
                    out_items.append({"index": idx, "transactionId": tx_id, "result": existing})
                    continue
                try:
                    decision = evaluate_transaction(item, ai_enforcement=ai_enforcement)
                except ValueError as exc:
                    out_items.append({"index": idx, "transactionId": tx_id, "error": {"code": "validation_error", "message": str(exc)}})
                    failed += 1
                    continue
                try:
                    repo.save_decision(
                        tenant_id,
                        tx_id,
                        _clone_payload(item),
                        _clone_payload(decision),
                    )
                except RepositoryConflictError as exc:
                    existing = self._replay_conflict_or_respond_unavailable(
                        tenant_id,
                        tx_id,
                        "POST",
                        "/v1/decisions/batch",
                        request_id,
                        start,
                        exc,
                        respond_on_unresolved=False,
                    )
                    if existing is None:
                        out_items.append(
                            {
                                "index": idx,
                                "transactionId": tx_id,
                                "error": {
                                    "code": "idempotency_conflict_unresolved",
                                    "message": "concurrent decision write could not be replayed",
                                },
                            }
                        )
                        failed += 1
                        continue
                    out_items.append({"index": idx, "transactionId": tx_id, "result": existing})
                    continue
                except RepositoryError as exc:
                    out_items.append({"index": idx, "transactionId": tx_id, "error": {"code": "persistence_failed", "message": str(exc)}})
                    failed += 1
                    continue
                response = _clone_payload(decision)
                response["idempotent"] = False
                out_items.append({"index": idx, "transactionId": tx_id, "result": response})
                saved += 1

            self._respond_json("POST", "/v1/decisions/batch", HTTPStatus.OK, {"saved": saved, "failed": failed, "total": len(items), "items": out_items}, request_id, start)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A003
            print(json.dumps({"msg": format % args, "client": self.client_address[0]}))

    return Handler


def create_server(config: ServiceConfig) -> ThreadingHTTPServer:
    _validate_service_config(config)
    repo = create_repository(config)
    handler_cls = make_handler(repo, config)
    return DecisionThreadingHTTPServer((config.host, config.port), handler_cls)


def parse_args() -> ServiceConfig:
    parser = argparse.ArgumentParser(description="Run Deus Oculus HTTP decision service")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", default=8080, type=int)
    parser.add_argument("--db-path", default="deus_oculus.db")
    parser.add_argument("--db-backend", default="sqlite", choices=["sqlite", "postgres"])
    parser.add_argument("--db-url", default=os.getenv("DEUS_OCULUS_DB_URL", ""))
    parser.add_argument("--default-ai-enforcement", action="store_true")
    parser.add_argument("--rate-limit-per-minute", default=120, type=int)
    parser.add_argument("--jwt-secret", default=os.getenv("DEUS_OCULUS_JWT_SECRET", "dev-jwt-secret"))
    parser.add_argument("--jwt-issuer", default=os.getenv("DEUS_OCULUS_JWT_ISSUER", "deus-oculus"))
    parser.add_argument("--jwt-audience", default=os.getenv("DEUS_OCULUS_JWT_AUDIENCE", "deus-oculus-api"))
    parser.add_argument("--allowed-tenants", default=os.getenv("DEUS_OCULUS_ALLOWED_TENANTS", ""))
    parser.add_argument("--allowed-scopes", default=os.getenv("DEUS_OCULUS_ALLOWED_SCOPES", ""))
    parser.add_argument(
        "--allow-audit-read",
        action=argparse.BooleanOptionalAction,
        default=_env_flag("DEUS_OCULUS_ALLOW_AUDIT_READ", True),
    )
    parser.add_argument("--enable-legacy-api-key", action="store_true", default=_env_flag("DEUS_OCULUS_ENABLE_LEGACY_API_KEY"))
    parser.add_argument("--api-key", default=os.getenv("DEUS_OCULUS_API_KEY", "dev-api-key"))
    parser.add_argument("--legacy-api-key-header", default=os.getenv("DEUS_OCULUS_LEGACY_API_KEY_HEADER", "X-API-Key"))
    parser.add_argument(
        "--legacy-api-key-allowed-tenants",
        "--legacy-api-key-tenants",
        dest="legacy_api_key_allowed_tenants",
        default=os.getenv(
            "DEUS_OCULUS_LEGACY_API_KEY_ALLOWED_TENANTS",
            os.getenv("DEUS_OCULUS_LEGACY_API_KEY_TENANTS", ""),
        ),
    )
    parser.add_argument(
        "--legacy-api-key-allowed-scopes",
        "--legacy-api-key-scopes",
        dest="legacy_api_key_allowed_scopes",
        default=os.getenv(
            "DEUS_OCULUS_LEGACY_API_KEY_ALLOWED_SCOPES",
            os.getenv("DEUS_OCULUS_LEGACY_API_KEY_SCOPES", ""),
        ),
    )
    parser.add_argument(
        "--legacy-api-key-allowed-endpoints",
        dest="legacy_api_key_allowed_endpoints",
        default=os.getenv("DEUS_OCULUS_LEGACY_API_KEY_ALLOWED_ENDPOINTS", ""),
    )
    parser.add_argument("--max-request-bytes", default=int(os.getenv("DEUS_OCULUS_MAX_REQUEST_BYTES", "1048576")), type=int)
    parser.add_argument("--max-batch-items", default=int(os.getenv("DEUS_OCULUS_MAX_BATCH_ITEMS", "100")), type=int)
    args = parser.parse_args()
    config = ServiceConfig(
        host=args.host,
        port=args.port,
        db_path=args.db_path,
        db_backend=args.db_backend,
        db_url=args.db_url,
        default_ai_enforcement=args.default_ai_enforcement,
        rate_limit_per_minute=args.rate_limit_per_minute,
        jwt_secret=args.jwt_secret,
        jwt_issuer=args.jwt_issuer,
        jwt_audience=args.jwt_audience,
        allowed_tenants=_split_csv_items(args.allowed_tenants),
        allowed_scopes=_split_csv_items(args.allowed_scopes),
        allow_audit_read=args.allow_audit_read,
        enable_legacy_api_key=args.enable_legacy_api_key,
        api_key=args.api_key,
        legacy_api_key_header=args.legacy_api_key_header,
        legacy_api_key_allowed_tenants=_split_csv_items(args.legacy_api_key_allowed_tenants),
        legacy_api_key_allowed_scopes=_split_csv_items(args.legacy_api_key_allowed_scopes),
        legacy_api_key_allowed_endpoints=_split_csv_items(args.legacy_api_key_allowed_endpoints),
        max_request_bytes=max(1024, args.max_request_bytes),
        max_batch_items=max(1, args.max_batch_items),
    )
    _validate_service_config(config)
    return config


def main() -> int:
    config = parse_args()
    if config.db_backend == "sqlite":
        Path(config.db_path).parent.mkdir(parents=True, exist_ok=True)
    server = create_server(config)
    print(json.dumps({
        "service": "deus-oculus",
        "host": config.host,
        "port": config.port,
        "db_backend": config.db_backend,
        "db_path": config.db_path if config.db_backend == "sqlite" else None,
        "db_url_set": bool(config.db_url),
        "default_ai_enforcement": config.default_ai_enforcement,
        "auth": "jwt",
        "jwt_issuer": config.jwt_issuer,
        "jwt_audience": config.jwt_audience,
        "allowed_tenants": list(config.allowed_tenants),
        "allowed_scopes": list(config.allowed_scopes),
        "allow_audit_read": config.allow_audit_read,
        "legacy_api_key_enabled": config.enable_legacy_api_key,
        "legacy_api_key_header": config.legacy_api_key_header,
        "legacy_api_key_allowed_tenants": list(config.legacy_api_key_allowed_tenants),
        "legacy_api_key_allowed_scopes": list(config.legacy_api_key_allowed_scopes),
        "legacy_api_key_allowed_endpoints": list(config.legacy_api_key_allowed_endpoints),
        "max_request_bytes": config.max_request_bytes,
        "max_batch_items": config.max_batch_items,
        "rate_limit_per_minute": config.rate_limit_per_minute,
    }))
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
