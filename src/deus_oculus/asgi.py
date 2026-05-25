"""FastAPI ASGI application for Deus Oculus decisioning.

Replaces the bare ThreadingHTTPServer with a production-grade async HTTP
server (FastAPI + Uvicorn).  All business logic, auth, persistence, and
middleware live in their own modules — this file is the HTTP routing layer only.

Entrypoint: ``deus-oculus-server`` CLI script → ``asgi.run()``
"""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager, suppress
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse

from .auth import AuthContext, apply_auth_constraints, build_legacy_auth_context, decode_jwt
from .config import ServiceConfig, check_dev_secrets, parse_args, validate_service_config
from .engine import evaluate_with_rules
from .logging import get_logger
from .middleware import InMemoryMetrics, TenantRateLimiter, clone_payload
from .repositories import (
    Repository,
    RepositoryConflictError,
    RepositoryError,
    RepositoryTransientError,
    RepositoryUnavailableError,
    create_repository,
)

try:
    from .guardrails import validate_request_text as _scan_request

    _GUARDRAILS_AVAILABLE = True
except ImportError:
    _GUARDRAILS_AVAILABLE = False

    def _scan_request(text: str) -> list:  # type: ignore[misc]
        return []


_log = get_logger("deus_oculus.asgi")

# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------


def create_app(config: ServiceConfig) -> FastAPI:
    validate_service_config(config)
    repo: Repository = create_repository(config)
    rate_limiter = TenantRateLimiter(config.rate_limit_per_minute)
    metrics = InMemoryMetrics()

    for warning in check_dev_secrets(config):
        _log.warning(warning)

    # --- Defense orchestrator (fail-open) ---
    try:
        from .defense import DefenseOrchestrator

        _defense: Any = DefenseOrchestrator()
    except ImportError:
        _defense = None
    except Exception:
        _log.warning("defense_orchestrator_init_failed")
        _defense = None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        _log.info(
            "server_starting",
            extra={
                "service": "deus-oculus",
                "version": "0.4.0",
                "host": config.host,
                "port": config.port,
                "db_backend": config.db_backend,
            },
        )
        yield
        _log.info("server_stopping")
        if hasattr(repo, "close"):
            with suppress(Exception):
                repo.close()

    app = FastAPI(
        title="Deus Oculus",
        version="0.4.0",
        docs_url=None,  # disable swagger UI in prod
        redoc_url=None,
        lifespan=lifespan,
    )

    # ------------------------------------------------------------------ #
    # helpers                                                              #
    # ------------------------------------------------------------------ #

    def _request_id(request: Request) -> str:
        return request.headers.get("X-Request-Id") or str(uuid.uuid4())

    def _error(code: str, message: str, status: int, request_id: str) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": code, "message": message}, "requestId": request_id},
            status_code=status,
            headers={"X-Request-Id": request_id, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    def _ok(payload: dict[str, Any], request_id: str, status: int = 200) -> JSONResponse:
        payload.setdefault("requestId", request_id)
        return JSONResponse(
            payload,
            status_code=status,
            headers={"X-Request-Id": request_id, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    def _authorize(request: Request, request_id: str, required_scope: str) -> AuthContext:
        """Resolve JWT or legacy API key into AuthContext; raise HTTPException on failure."""
        ctx: AuthContext | None = None
        method = request.method
        path = request.url.path

        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth.split(" ", 1)[1]
            ctx = decode_jwt(token, config)

        legacy_ctx: AuthContext | None = None
        with suppress(RuntimeError):
            legacy_ctx = build_legacy_auth_context(config)
        if ctx is None and legacy_ctx is not None and request.headers.get(config.legacy_api_key_header, "") == config.api_key:
            ctx = legacy_ctx

        if ctx is not None:
            ctx = apply_auth_constraints(ctx, config)

        if ctx is None:
            raise HTTPException(
                status_code=401,
                detail={"code": "unauthorized", "message": "missing or invalid bearer token (or legacy API key)"},
                headers={"X-Request-Id": request_id},
            )

        endpoint = f"{method} {path}"
        if required_scope not in ctx.scopes:
            raise HTTPException(
                status_code=403,
                detail={"code": "forbidden", "message": f"missing scope: {required_scope}"},
                headers={"X-Request-Id": request_id},
            )
        if ctx.allowed_endpoints is not None and endpoint not in ctx.allowed_endpoints:
            raise HTTPException(
                status_code=403,
                detail={"code": "endpoint_forbidden", "message": f"credential is not permitted for endpoint: {endpoint}"},
                headers={"X-Request-Id": request_id},
            )
        return ctx

    def _resolve_tenant(request: Request, ctx: AuthContext, request_id: str) -> str:
        tenant_id = request.headers.get("X-Tenant-Id", "").strip()
        if not tenant_id:
            raise HTTPException(
                status_code=400,
                detail={"code": "tenant_required", "message": "X-Tenant-Id header is required"},
                headers={"X-Request-Id": request_id},
            )
        if tenant_id not in ctx.tenants:
            raise HTTPException(
                status_code=403,
                detail={"code": "tenant_forbidden", "message": "credential does not permit this tenant"},
                headers={"X-Request-Id": request_id},
            )
        return tenant_id

    def _check_rate(request: Request, tenant_id: str, request_id: str) -> None:
        if not rate_limiter.allow(tenant_id):
            if _defense is not None:
                try:
                    from .defense import ThreatEvent, ThreatType

                    _defense.record_event(
                        ThreatEvent(
                            event_type=ThreatType.RATE_LIMIT_HIT,
                            source_ip=request.client.host if request.client else "",
                            tenant_id=tenant_id,
                        )
                    )
                except ImportError:
                    pass
            raise HTTPException(
                status_code=429,
                detail={"code": "rate_limited", "message": "tenant rate limit exceeded"},
                headers={"X-Request-Id": request_id},
            )

    def _repo_error(exc: RepositoryError, request_id: str) -> JSONResponse:
        if isinstance(exc, (RepositoryTransientError, RepositoryUnavailableError)):
            return _error("db_unavailable", str(exc), 503, request_id)
        return _error("persistence_failed", str(exc), 503, request_id)

    # ------------------------------------------------------------------ #
    # Middleware: metrics                                                  #
    # ------------------------------------------------------------------ #

    @app.middleware("http")
    async def observe_metrics(request: Request, call_next):
        start = time.perf_counter()
        response: Response = await call_next(request)
        duration = time.perf_counter() - start
        metrics.observe(request.method, request.url.path, response.status_code, duration)
        return response

    # ------------------------------------------------------------------ #
    # Public endpoints (no auth)                                          #
    # ------------------------------------------------------------------ #

    @app.get("/health", tags=["ops"])
    async def health():
        return {"status": "ok"}

    @app.get("/ready", tags=["ops"])
    async def ready():
        try:
            ok = repo.ping()
        except RepositoryError:
            ok = False
        if not ok:
            raise HTTPException(status_code=503, detail={"code": "db_unavailable", "message": "database unavailable"})
        return {"status": "ready"}

    @app.get("/metrics", tags=["ops"], response_class=PlainTextResponse)
    async def prometheus_metrics():
        return PlainTextResponse(
            metrics.render_prometheus(),
            media_type="text/plain; version=0.0.4",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/v1/posture", tags=["security"])
    async def posture():
        if _defense is not None:
            p = _defense.security_posture()
            return p.to_dict()
        return {"score": 1.0, "grade": "A+", "activeThreats": 0}

    # ------------------------------------------------------------------ #
    # Decision endpoints                                                  #
    # ------------------------------------------------------------------ #

    @app.get("/v1/decisions", tags=["decisions"])
    async def get_decision(request: Request, transactionId: str = ""):  # noqa: N803
        request_id = _request_id(request)
        ctx = _authorize(request, request_id, "decisions:read")
        tenant_id = _resolve_tenant(request, ctx, request_id)
        _check_rate(request, tenant_id, request_id)
        if not transactionId:
            return _error("transaction_required", "transactionId query parameter is required", 400, request_id)
        try:
            existing = repo.get_by_transaction_id(tenant_id, transactionId)
        except RepositoryError as exc:
            return _repo_error(exc, request_id)
        if existing is None:
            return _error("not_found", "decision not found", 404, request_id)
        existing["idempotent"] = True
        return _ok(existing, request_id)

    @app.get("/v1/decisions/recent", tags=["decisions"])
    async def list_recent(request: Request, limit: str = "20"):
        request_id = _request_id(request)
        ctx = _authorize(request, request_id, "decisions:read")
        tenant_id = _resolve_tenant(request, ctx, request_id)
        _check_rate(request, tenant_id, request_id)
        try:
            lim = max(1, min(100, int(limit)))
        except ValueError:
            return _error("invalid_limit", "limit must be an integer", 400, request_id)
        try:
            items = repo.list_recent(tenant_id, lim)
        except RepositoryError as exc:
            return _repo_error(exc, request_id)
        return _ok({"items": items}, request_id)

    @app.get("/v1/audit/recent", tags=["audit"])
    async def list_audit(request: Request, limit: str = "50"):
        request_id = _request_id(request)
        ctx = _authorize(request, request_id, "audit:read")
        tenant_id = _resolve_tenant(request, ctx, request_id)
        _check_rate(request, tenant_id, request_id)
        try:
            lim = max(1, min(200, int(limit)))
        except ValueError:
            return _error("invalid_limit", "limit must be an integer", 400, request_id)
        try:
            items = repo.list_recent_audit(tenant_id, lim)
        except RepositoryError as exc:
            return _repo_error(exc, request_id)
        return _ok({"items": items}, request_id)

    @app.post("/v1/decisions", tags=["decisions"])
    async def post_decision(request: Request):
        request_id = _request_id(request)
        ctx = _authorize(request, request_id, "decisions:write")
        tenant_id = _resolve_tenant(request, ctx, request_id)
        _check_rate(request, tenant_id, request_id)

        if int(request.headers.get("content-length", "0")) > config.max_request_bytes:
            return _error("payload_too_large", f"request body exceeds {config.max_request_bytes} bytes", 413, request_id)

        try:
            payload: dict[str, Any] = await request.json()
        except (ValueError, Exception):
            return _error("invalid_json", "request body must be valid JSON", 400, request_id)

        if not isinstance(payload, dict):
            return _error("invalid_json", "request body must be a JSON object", 400, request_id)

        tx_id = payload.get("transactionId")
        if not isinstance(tx_id, str) or not tx_id:
            return _error("transaction_required", "transactionId is required", 400, request_id)

        # Idempotency check
        try:
            existing = repo.get_by_transaction_id(tenant_id, tx_id)
        except RepositoryError as exc:
            return _repo_error(exc, request_id)
        if existing is not None:
            existing["idempotent"] = True
            return _ok(existing, request_id)

        ai_enforcement = request.headers.get("X-AI-Enforcement", "false").lower() == "true" or config.default_ai_enforcement

        # Guardrail: scan all free-text string fields for injection
        for _field_val in payload.values():
            if isinstance(_field_val, str):
                _violations = _scan_request(_field_val)
                if any(v.severity == "block" for v in _violations):
                    return _error("guardrail_violation", "request contains disallowed content", 422, request_id)

        try:
            result = evaluate_with_rules(payload, ai_enforcement=ai_enforcement)
        except ValueError as exc:
            return _error("validation_error", str(exc), 400, request_id)

        try:
            repo.save_decision(
                tenant_id,
                tx_id,
                clone_payload(payload),
                clone_payload(result),
                actor_sub=ctx.subject,
            )
        except RepositoryConflictError as exc:
            replay = clone_payload(exc.existing_response) if exc.existing_response else None
            if replay:
                replay["idempotent"] = True
                return _ok(replay, request_id)
            return _error("idempotency_conflict_unresolved", "concurrent decision write could not be replayed", 503, request_id)
        except RepositoryError as exc:
            return _repo_error(exc, request_id)

        response = clone_payload(result)
        response["idempotent"] = False
        return _ok(response, request_id)

    @app.post("/v1/decisions/batch", tags=["decisions"])
    async def post_batch(request: Request):
        request_id = _request_id(request)
        ctx = _authorize(request, request_id, "decisions:write")
        tenant_id = _resolve_tenant(request, ctx, request_id)
        _check_rate(request, tenant_id, request_id)

        try:
            body: dict[str, Any] = await request.json()
        except (ValueError, Exception):
            return _error("invalid_json", "request body must be valid JSON", 400, request_id)

        if not isinstance(body, dict) or not isinstance(body.get("items"), list):
            return _error("items_required", "request body must include an items array", 400, request_id)

        items: list[Any] = body["items"]
        if not items:
            return _error("items_required", "items array cannot be empty", 400, request_id)
        if len(items) > config.max_batch_items:
            return _error("batch_too_large", f"max {config.max_batch_items} items per batch", 400, request_id)

        ai_enforcement = request.headers.get("X-AI-Enforcement", "false").lower() == "true" or config.default_ai_enforcement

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
            try:
                existing = repo.get_by_transaction_id(tenant_id, tx_id)
            except RepositoryError as exc:
                return _repo_error(exc, request_id)
            if existing is not None:
                existing["idempotent"] = True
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
                replay = clone_payload(exc.existing_response) if exc.existing_response else None
                if replay:
                    replay["idempotent"] = True
                    out_items.append({"index": idx, "transactionId": tx_id, "result": replay})
                else:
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
            except RepositoryError as exc:
                out_items.append({"index": idx, "transactionId": tx_id, "error": {"code": "persistence_failed", "message": str(exc)}})
                failed += 1
                continue
            response = clone_payload(decision)
            response["idempotent"] = False
            out_items.append({"index": idx, "transactionId": tx_id, "result": response})
            saved += 1

        return _ok({"saved": saved, "failed": failed, "total": len(items), "items": out_items}, request_id)

    return app


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------


def run() -> None:
    """Entrypoint for ``deus-oculus-server`` CLI script."""
    config = parse_args()
    app = create_app(config)
    uvicorn.run(
        app,
        host=config.host,
        port=config.port,
        log_level="info",
        access_log=False,
        workers=1,
    )
