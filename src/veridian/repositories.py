"""Decision persistence repositories for Veridian.

Provides SQLite and PostgreSQL backends with a shared Repository protocol,
idempotent write semantics, and structured error hierarchy.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Protocol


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


class Repository(Protocol):
    def ping(self) -> bool: ...
    def get_by_transaction_id(self, tenant_id: str, transaction_id: str) -> dict[str, Any] | None: ...
    def list_recent(self, tenant_id: str, limit: int = 20) -> list[dict[str, Any]]: ...
    def list_recent_audit(self, tenant_id: str, limit: int = 50) -> list[dict[str, Any]]: ...
    def add_audit_event(
        self, tenant_id: str, event_type: str, details: dict[str, Any], transaction_id: str | None = None, actor_sub: str | None = None
    ) -> None: ...
    def save_decision(
        self,
        tenant_id: str,
        transaction_id: str,
        request_payload: dict[str, Any],
        response_payload: dict[str, Any],
        actor_sub: str | None = None,
    ) -> None: ...


IDEMPOTENT_REPLAY_ATTEMPTS = 5
IDEMPOTENT_REPLAY_DELAY_S = 0.02


def _decision_saved_audit_details(response_payload: dict[str, Any]) -> dict[str, Any]:
    """Build the audit payload for a persisted decision."""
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
                    actor_sub TEXT,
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

    def _insert_audit_event(
        self,
        conn: sqlite3.Connection,
        tenant_id: str,
        event_type: str,
        details: dict[str, Any],
        transaction_id: str | None = None,
        actor_sub: str | None = None,
    ) -> None:
        conn.execute(
            "INSERT INTO audit_events (tenant_id, transaction_id, actor_sub, event_type, details_json) VALUES (?, ?, ?, ?, ?)",
            (tenant_id, transaction_id, actor_sub, event_type, json.dumps(details, sort_keys=True)),
        )

    def add_audit_event(
        self, tenant_id: str, event_type: str, details: dict[str, Any], transaction_id: str | None = None, actor_sub: str | None = None
    ) -> None:
        try:
            with self._connect() as conn:
                self._insert_audit_event(conn, tenant_id, event_type, details, transaction_id, actor_sub)
                conn.commit()
        except sqlite3.Error as exc:
            raise self._classify_sqlite_error(exc, operation="audit write") from exc

    def save_decision(
        self,
        tenant_id: str,
        transaction_id: str,
        request_payload: dict[str, Any],
        response_payload: dict[str, Any],
        actor_sub: str | None = None,
    ) -> None:
        audit_details = _decision_saved_audit_details(response_payload)
        try:
            with self._connect() as conn:
                try:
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
                        actor_sub=actor_sub,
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
    Optionally uses psycopg_pool for connection pooling if available.
    """

    def __init__(self, db_url: str, pool_min: int = 2, pool_max: int = 10) -> None:
        try:
            import psycopg
        except Exception as exc:
            raise RuntimeError("psycopg is required for postgres backend") from exc
        self._psycopg = psycopg
        self.db_url = db_url
        self._pool: Any | None = None

        # Try to use connection pooling
        try:
            from psycopg_pool import ConnectionPool

            self._pool = ConnectionPool(
                conninfo=db_url,
                min_size=pool_min,
                max_size=pool_max,
                max_idle=300.0,  # 5 min idle before releasing
                max_lifetime=3600.0,  # 1 hour max connection lifetime
                reconnect_timeout=30.0,
                open=True,
            )
        except ImportError:
            self._pool = None  # Fall back to per-request connections

        self._init_db()

    def _connect(self) -> Any:
        if self._pool is not None:
            return self._pool.connection()
        return self._psycopg.connect(self.db_url)

    @staticmethod
    def _set_audit_tenant_context(conn: Any, tenant_id: str) -> None:
        """Set transaction-local tenant context before touching RLS-protected audit rows."""
        if (
            not isinstance(tenant_id, str)
            or not tenant_id
            or tenant_id != tenant_id.strip()
            or len(tenant_id) > 128
        ):
            raise ValueError("A valid tenant_id is required for audit access")
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('veridian.tenant_id', %s, true)", (tenant_id,))

    def close(self) -> None:
        """Shutdown the connection pool if active."""
        if self._pool is not None:
            self._pool.close()

    def ping(self) -> bool:
        try:
            with self._connect() as conn, conn.cursor() as cur:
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
                        actor_sub TEXT,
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

    def _existing_response(self, conn: Any, tenant_id: str, transaction_id: str) -> dict[str, Any] | None:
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
            with self._connect() as conn, conn.cursor(row_factory=self._psycopg.rows.dict_row) as cur:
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
                self._set_audit_tenant_context(conn, tenant_id)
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

    def _insert_audit_event(
        self,
        conn: Any,
        tenant_id: str,
        event_type: str,
        details: dict[str, Any],
        transaction_id: str | None = None,
        actor_sub: str | None = None,
    ) -> None:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO audit_events (tenant_id, transaction_id, actor_sub, event_type, details_json) VALUES (%s, %s, %s, %s, %s)",
                (tenant_id, transaction_id, actor_sub, event_type, json.dumps(details, sort_keys=True)),
            )

    def add_audit_event(
        self, tenant_id: str, event_type: str, details: dict[str, Any], transaction_id: str | None = None, actor_sub: str | None = None
    ) -> None:
        try:
            with self._connect() as conn:
                self._set_audit_tenant_context(conn, tenant_id)
                self._insert_audit_event(conn, tenant_id, event_type, details, transaction_id, actor_sub)
                conn.commit()
        except Exception as exc:
            raise self._classify_postgres_error(exc, operation="audit write") from exc

    def save_decision(
        self,
        tenant_id: str,
        transaction_id: str,
        request_payload: dict[str, Any],
        response_payload: dict[str, Any],
        actor_sub: str | None = None,
    ) -> None:
        audit_details = _decision_saved_audit_details(response_payload)
        try:
            with self._connect() as conn:
                self._set_audit_tenant_context(conn, tenant_id)
                try:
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
                        actor_sub=actor_sub,
                    )
                    conn.commit()
                except RepositoryConflictError:
                    raise
                except Exception as exc:
                    conn.rollback()
                    raise self._classify_postgres_error(exc, operation="decision write") from exc
        except RepositoryError:
            raise


def create_repository(config: Any) -> Repository:
    """Factory that returns the appropriate repository backend."""
    if config.db_backend == "sqlite":
        return SQLiteDecisionRepository(config.db_path)
    if config.db_backend == "postgres":
        if not config.db_url:
            raise RuntimeError("db_url is required for postgres backend")
        return PostgresDecisionRepository(config.db_url)
    raise RuntimeError(f"unsupported db backend: {config.db_backend}")
