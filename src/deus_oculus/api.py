"""HTTP API service for Deus Oculus decisioning.

Production-oriented baseline features:
- health and readiness endpoints
- JWT-authenticated decision endpoints (legacy API-key optional)
- pluggable repository backends (SQLite + PostgreSQL)
- tenant-aware idempotency by (tenant_id, transaction_id)
- decision and audit retrieval endpoints
- in-memory per-tenant rate limiting
- Prometheus-style metrics endpoint
- graceful shutdown signal handling

This module is the HTTP handler layer only. Business logic, config,
auth, persistence, and middleware live in their own modules.
"""

from __future__ import annotations

import json
import signal
import threading
import time
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlparse

from .logging import get_logger

_log = get_logger("deus_oculus.api")

# --- New modular imports ---
from .auth import AuthContext, apply_auth_constraints, build_legacy_auth_context, decode_jwt  # noqa: E402
from .config import ServiceConfig, check_dev_secrets, parse_args, validate_service_config  # noqa: E402
from .engine import evaluate_with_rules  # noqa: E402
from .middleware import (  # noqa: E402
    HandlerSharedState,
    InMemoryMetrics,
    TenantRateLimiter,
    clone_payload,
    json_response,
)
from .repositories import (  # noqa: E402
    IDEMPOTENT_REPLAY_ATTEMPTS,
    IDEMPOTENT_REPLAY_DELAY_S,
    PostgresDecisionRepository,
    Repository,
    RepositoryConflictError,
    RepositoryError,
    RepositoryPersistenceError,
    RepositoryTransientError,
    RepositoryUnavailableError,
    SQLiteDecisionRepository,
    create_repository,
)

# --- Backward-compatible re-exports ---
# Tests and external code import these from deus_oculus.api
__all__ = [
    "AuthContext",
    "HandlerSharedState",
    "InMemoryMetrics",
    "PostgresDecisionRepository",
    "Repository",
    "RepositoryConflictError",
    "RepositoryError",
    "RepositoryPersistenceError",
    "RepositoryTransientError",
    "RepositoryUnavailableError",
    "SQLiteDecisionRepository",
    "ServiceConfig",
    "TenantRateLimiter",
    "create_repository",
    "create_server",
    "main",
    "make_handler",
    "parse_args",
]

OPENAPI_SPEC_PATH = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.json"
DECISION_REQUEST_CONTRACT_PATH = Path(__file__).resolve().parents[2] / "contracts" / "decision-envelope.schema.json"


def _read_openapi_spec_bytes() -> bytes:
    if not DECISION_REQUEST_CONTRACT_PATH.exists():
        raise FileNotFoundError(f"missing decision request contract: {DECISION_REQUEST_CONTRACT_PATH}")
    return OPENAPI_SPEC_PATH.read_bytes()


class DecisionThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


def make_handler(repo: Repository, config: ServiceConfig):
    # Import defense orchestrator (fail-open if unavailable)
    try:
        from .defense import DefenseOrchestrator

        _defense = DefenseOrchestrator()
    except Exception:
        _defense = None

    shared_state = HandlerSharedState(
        rate_limiter=TenantRateLimiter(config.rate_limit_per_minute),
        metrics=InMemoryMetrics(),
        defense_orchestrator=_defense,
    )

    class Handler(BaseHTTPRequestHandler):
        disable_nagle_algorithm = True  # Optimization: TCP_NODELAY for lower P99 latency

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
            existing = clone_payload(existing)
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

            for attempt in range(IDEMPOTENT_REPLAY_ATTEMPTS):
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
                if attempt < IDEMPOTENT_REPLAY_ATTEMPTS - 1:
                    time.sleep(IDEMPOTENT_REPLAY_DELAY_S)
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
            existing_response = clone_payload(exc.existing_response) if exc.existing_response is not None else None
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
            json_response(self, status, payload, request_id)
            self._record(method, path, status, start_time)

        def _respond_error(self, method: str, path: str, status: int, code: str, message: str, request_id: str, start_time: float) -> None:
            self._respond_json(method, path, status, {"error": {"code": code, "message": message}}, request_id, start_time)

        def _authorize(self, request_id: str, method: str, path: str, start_time: float, required_scope: str) -> AuthContext | None:
            ctx: AuthContext | None = None
            endpoint = f"{method} {path}"

            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                token = auth.split(" ", 1)[1]
                ctx = decode_jwt(token, config)

            legacy_ctx = build_legacy_auth_context(config)
            if ctx is None and legacy_ctx is not None and self.headers.get(config.legacy_api_key_header, "") == config.api_key:
                ctx = legacy_ctx

            if ctx is not None:
                ctx = apply_auth_constraints(ctx, config)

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
                self._respond_error(
                    method, path, HTTPStatus.FORBIDDEN, "forbidden", f"missing scope: {required_scope}", request_id, start_time
                )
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
                self._respond_error(
                    method, path, HTTPStatus.BAD_REQUEST, "tenant_required", "X-Tenant-Id header is required", request_id, start_time
                )
                return None
            if tenant_id not in ctx.tenants:
                self._respond_error(
                    method, path, HTTPStatus.FORBIDDEN, "tenant_forbidden", "credential does not permit this tenant", request_id, start_time
                )
                return None
            return tenant_id

        def _rate_limit(self, tenant_id: str, request_id: str, method: str, path: str, start_time: float) -> bool:
            if not shared_state.rate_limiter.allow(tenant_id):
                # Record threat event for adaptive defense
                if shared_state.defense_orchestrator is not None:
                    try:
                        from .defense import ThreatEvent, ThreatType

                        shared_state.defense_orchestrator.record_event(
                            ThreatEvent(
                                event_type=ThreatType.RATE_LIMIT_HIT,
                                source_ip=self.client_address[0] if self.client_address else "",
                                tenant_id=tenant_id,
                            )
                        )
                    except Exception:
                        pass  # Fail-open
                self._respond_error(
                    method, path, HTTPStatus.TOO_MANY_REQUESTS, "rate_limited", "tenant rate limit exceeded", request_id, start_time
                )
                return False
            return True

        def _read_json_body(self, method: str, path: str, request_id: str, start_time: float) -> dict[str, Any] | list[Any] | None:
            raw_content_length = self.headers.get("Content-Length", "")
            try:
                content_length = int(raw_content_length)
            except ValueError:
                self._respond_error(
                    method,
                    path,
                    HTTPStatus.BAD_REQUEST,
                    "invalid_content_length",
                    "Content-Length must be an integer",
                    request_id,
                    start_time,
                )
                return None

            if content_length < 0:
                self._respond_error(
                    method,
                    path,
                    HTTPStatus.BAD_REQUEST,
                    "invalid_content_length",
                    "Content-Length must be non-negative",
                    request_id,
                    start_time,
                )
                return None
            if content_length == 0:
                self._respond_error(
                    method, path, HTTPStatus.BAD_REQUEST, "invalid_json", "request body must not be empty", request_id, start_time
                )
                return None
            if content_length > config.max_request_bytes:
                self._respond_error(
                    method,
                    path,
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    "payload_too_large",
                    f"request body exceeds {config.max_request_bytes} bytes",
                    request_id,
                    start_time,
                )
                return None

            raw_body = self.rfile.read(content_length)
            if len(raw_body) != content_length:
                self._respond_error(
                    method,
                    path,
                    HTTPStatus.BAD_REQUEST,
                    "invalid_content_length",
                    "Content-Length does not match request body",
                    request_id,
                    start_time,
                )
                return None

            try:
                from typing import cast

                return cast("dict[str, Any] | list[Any] | None", json.loads(raw_body.decode("utf-8")))
            except json.JSONDecodeError:
                self._respond_error(
                    method, path, HTTPStatus.BAD_REQUEST, "invalid_json", "request body must be valid JSON", request_id, start_time
                )
                return None

        def do_GET(self) -> None:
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
                    self._respond_error(
                        "GET", "/ready", HTTPStatus.SERVICE_UNAVAILABLE, "db_unavailable", "database unavailable", request_id, start
                    )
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
            if parsed.path == "/v1/posture":
                if shared_state.defense_orchestrator is not None:
                    posture = shared_state.defense_orchestrator.security_posture()
                    self._respond_json("GET", "/v1/posture", HTTPStatus.OK, posture.to_dict(), request_id, start)
                else:
                    self._respond_json(
                        "GET", "/v1/posture", HTTPStatus.OK, {"score": 1.0, "grade": "A+", "activeThreats": 0}, request_id, start
                    )
                return
            if parsed.path == "/openapi.json":
                try:
                    body = _read_openapi_spec_bytes()
                except OSError as exc:
                    self._respond_error(
                        "GET", "/openapi.json", HTTPStatus.INTERNAL_SERVER_ERROR, "openapi_unavailable", str(exc), request_id, start
                    )
                    return
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                self._record("GET", "/openapi.json", HTTPStatus.OK, start)
                return

            # --- Dashboard & Static Files ---
            static_dir = Path(__file__).parent / "static"
            if parsed.path in ("/", "/dashboard"):
                html_path = static_dir / "index.html"
                if html_path.exists():
                    body = html_path.read_bytes()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    self._record("GET", "/dashboard", HTTPStatus.OK, start)
                    return
            if parsed.path == "/manifest.json":
                manifest_path = static_dir / "manifest.json"
                if manifest_path.exists():
                    body = manifest_path.read_bytes()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/manifest+json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    self._record("GET", "/manifest.json", HTTPStatus.OK, start)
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
                    self._respond_error(
                        "GET",
                        "/v1/decisions",
                        HTTPStatus.BAD_REQUEST,
                        "transaction_required",
                        "transactionId query parameter is required",
                        request_id,
                        start,
                    )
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
                    self._respond_error(
                        "GET",
                        "/v1/decisions/recent",
                        HTTPStatus.BAD_REQUEST,
                        "invalid_limit",
                        "limit must be an integer",
                        request_id,
                        start,
                    )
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
                    self._respond_error(
                        "GET", "/v1/audit/recent", HTTPStatus.BAD_REQUEST, "invalid_limit", "limit must be an integer", request_id, start
                    )
                    return
                try:
                    items = repo.list_recent_audit(tenant_id, limit)
                except RepositoryError as exc:
                    self._repo_error_response("GET", "/v1/audit/recent", request_id, start, exc)
                    return
                self._respond_json("GET", "/v1/audit/recent", HTTPStatus.OK, {"items": items}, request_id, start)
                return

            self._respond_error("GET", parsed.path or "unknown", HTTPStatus.NOT_FOUND, "not_found", "endpoint not found", request_id, start)

        def do_POST(self) -> None:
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
                if not isinstance(payload, dict):
                    self._respond_error(
                        "POST",
                        "/v1/decisions",
                        HTTPStatus.BAD_REQUEST,
                        "invalid_json",
                        "request body must be a JSON object",
                        request_id,
                        start,
                    )
                    return
                tx_id = payload.get("transactionId")
                if not isinstance(tx_id, str) or not tx_id:
                    self._respond_error(
                        "POST",
                        "/v1/decisions",
                        HTTPStatus.BAD_REQUEST,
                        "transaction_required",
                        "transactionId is required",
                        request_id,
                        start,
                    )
                    return
                existing, lookup_ok = self._existing_idempotent_response(tenant_id, tx_id, "POST", "/v1/decisions", request_id, start)
                if not lookup_ok:
                    return
                if existing is not None:
                    self._respond_json("POST", "/v1/decisions", HTTPStatus.OK, existing, request_id, start)
                    return
                try:
                    payload_dict = cast("dict[str, Any]", payload)
                    result = evaluate_with_rules(payload_dict, ai_enforcement=ai_enforcement)
                except ValueError as exc:
                    self._respond_error("POST", "/v1/decisions", HTTPStatus.BAD_REQUEST, "validation_error", str(exc), request_id, start)
                    return
                try:
                    repo.save_decision(
                        tenant_id,
                        tx_id,
                        clone_payload(payload_dict),
                        clone_payload(result),
                        actor_sub=ctx.subject,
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
                response = clone_payload(result)
                response["idempotent"] = False
                self._respond_json("POST", "/v1/decisions", HTTPStatus.OK, response, request_id, start)
                return

            if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
                self._respond_error(
                    "POST",
                    "/v1/decisions/batch",
                    HTTPStatus.BAD_REQUEST,
                    "items_required",
                    "request body must include an items array",
                    request_id,
                    start,
                )
                return
            items = payload["items"]
            if not items:
                self._respond_error(
                    "POST",
                    "/v1/decisions/batch",
                    HTTPStatus.BAD_REQUEST,
                    "items_required",
                    "items array cannot be empty",
                    request_id,
                    start,
                )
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
                    decision = evaluate_with_rules(item, ai_enforcement=ai_enforcement)
                except ValueError as exc:
                    out_items.append({"index": idx, "transactionId": tx_id, "error": {"code": "validation_error", "message": str(exc)}})
                    failed += 1
                    continue
                try:
                    repo.save_decision(
                        tenant_id,
                        tx_id,
                        clone_payload(item),
                        clone_payload(decision),
                        actor_sub=ctx.subject,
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
                response = clone_payload(decision)
                response["idempotent"] = False
                out_items.append({"index": idx, "transactionId": tx_id, "result": response})
                saved += 1

            self._respond_json(
                "POST",
                "/v1/decisions/batch",
                HTTPStatus.OK,
                {"saved": saved, "failed": failed, "total": len(items), "items": out_items},
                request_id,
                start,
            )

        def log_message(self, fmt: str, *args: object) -> None:
            _log.debug(fmt % args, extra={"client": self.client_address[0]})

    return Handler


def create_server(config: ServiceConfig) -> ThreadingHTTPServer:
    validate_service_config(config)
    repo = create_repository(config)
    handler_cls = make_handler(repo, config)
    srv = DecisionThreadingHTTPServer((config.host, config.port), handler_cls)
    srv._repo = repo  # type: ignore[attr-defined]
    return srv


def main() -> int:
    config = parse_args()

    # Surface security warnings at startup
    for warning in check_dev_secrets(config):
        _log.warning(warning)

    if config.db_backend == "sqlite":
        Path(config.db_path).parent.mkdir(parents=True, exist_ok=True)
    server = create_server(config)

    # Graceful shutdown on SIGTERM/SIGINT
    def _shutdown_handler(signum: int, frame: Any) -> None:
        _log.info("received shutdown signal", extra={"signal": signum})
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown_handler)
    signal.signal(signal.SIGINT, _shutdown_handler)

    _log.info(
        "server_starting",
        extra={
            "service": "deus-oculus",
            "version": "0.3.0",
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
            "rate_limit_per_minute": config.rate_limit_per_minute,
        },
    )
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
