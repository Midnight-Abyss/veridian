"""Explicit persistent-only banking API entrypoint.

This entrypoint is intentionally separate from the demo in-memory bank server
and the decisioning ASGI app. It requires a durable SQLAlchemy database URL,
a strong JWT secret, and an explicit tenant allowlist. It never seeds demo data.
"""
from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import uvicorn

from ...config import ServiceConfig, validate_service_config
from ..repositories import UnitOfWork
from ..services.persistent_banking_service import PersistentBankingService
from .persistent_app import create_persistent_banking_app

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from fastapi import FastAPI


def _normalize_database_url(value: str) -> str:
    if value.startswith("postgres://"):
        return "postgresql+psycopg://" + value[len("postgres://"):]
    if value.startswith("postgresql://"):
        return "postgresql+psycopg://" + value[len("postgresql://"):]
    return value


def build_persistent_banking_runtime(
    environ: Mapping[str, str] | None = None,
    *,
    unit_of_work_factory: Callable[..., UnitOfWork] = UnitOfWork,
) -> tuple[FastAPI, UnitOfWork, ServiceConfig]:
    """Build a persistent-only ASGI app from explicit deployment settings."""
    env = os.environ if environ is None else environ
    database_url = _normalize_database_url(env.get("VERIDIAN_BANKING_DATABASE_URL", "").strip())
    if not database_url:
        raise RuntimeError("VERIDIAN_BANKING_DATABASE_URL must identify durable storage")

    parsed_database_url = urlsplit(database_url)
    if database_url.startswith("postgresql+psycopg://"):
        if not parsed_database_url.hostname or not parsed_database_url.path.strip("/"):
            raise RuntimeError("PostgreSQL URL must include a host and database name")
        db_backend = "postgres"
    elif database_url.startswith("sqlite:////"):
        sqlite_path = database_url[len("sqlite:///"):]
        if not sqlite_path.startswith("/") or sqlite_path in {"", "/:memory:"}:
            raise RuntimeError("SQLite persistent storage requires an absolute filesystem path")
        if parsed_database_url.query or parsed_database_url.fragment:
            raise RuntimeError("SQLite URL query parameters and fragments are not supported")
        db_backend = "sqlite"
    else:
        raise RuntimeError("VERIDIAN_BANKING_DATABASE_URL must identify durable storage using PostgreSQL or an absolute file-backed SQLite URL")

    jwt_secret = env.get("VERIDIAN_JWT_SECRET", "")
    if len(jwt_secret.encode("utf-8")) < 32:
        raise RuntimeError("VERIDIAN_JWT_SECRET must contain at least 32 bytes")

    tenants = _csv_env_from(env, "VERIDIAN_ALLOWED_TENANTS")
    if not tenants or "*" in tenants:
        raise RuntimeError("VERIDIAN_ALLOWED_TENANTS must explicitly enumerate tenant IDs")
    if len(tenants) > 100 or len(set(tenants)) != len(tenants):
        raise RuntimeError("VERIDIAN_ALLOWED_TENANTS must contain at most 100 unique tenant IDs")
    if any(
        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", tenant) is None
        for tenant in tenants
    ):
        raise RuntimeError("VERIDIAN_ALLOWED_TENANTS contains an invalid tenant identifier")

    config = ServiceConfig(
        host=env.get("VERIDIAN_BANKING_HOST", "127.0.0.1"),
        port=int(env.get("VERIDIAN_BANKING_PORT", "8090")),
        db_backend=db_backend,
        db_url=database_url,
        jwt_secret=jwt_secret,
        jwt_issuer=env.get("VERIDIAN_JWT_ISSUER", "veridian"),
        jwt_audience=env.get("VERIDIAN_JWT_AUDIENCE", "veridian-banking"),
        allowed_tenants=tenants,
        allowed_scopes=("banking:read", "banking:write"),
        enable_legacy_api_key=False,
    )
    validate_service_config(config)

    uow = unit_of_work_factory(database_url)
    uow.verify_schema_revision("005_tenant_scoped_customer_email")
    service = PersistentBankingService(uow)
    app = create_persistent_banking_app(config, service)
    app.state.unit_of_work = uow
    # Dispose the connection pool when the ASGI server shuts down, including
    # deployments that import the app instead of invoking this module's main().
    app.router.on_shutdown.append(uow._engine.dispose)
    return app, uow, config


def _csv_env_from(env: Mapping[str, str], name: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in env.get(name, "").split(",") if part.strip())


def main() -> None:
    app, uow, config = build_persistent_banking_runtime()
    try:
        uvicorn.run(
            app,
            host=config.host,
            port=config.port,
            log_level="info",
            access_log=False,
            workers=1,
        )
    finally:
        uow._engine.dispose()


if __name__ == "__main__":
    main()
