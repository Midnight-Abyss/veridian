"""Explicit persistent-only banking API entrypoint.

This entrypoint is intentionally separate from the demo in-memory bank server
and the decisioning ASGI app. It requires a durable SQLAlchemy database URL,
a strong JWT secret, and an explicit tenant allowlist. It never seeds demo data.
"""
from __future__ import annotations

import os
from typing import TYPE_CHECKING

import uvicorn

from ...config import ServiceConfig, validate_service_config
from ..repositories import UnitOfWork
from ..services.persistent_banking_service import PersistentBankingService
from .persistent_app import create_persistent_banking_app

if TYPE_CHECKING:
    from collections.abc import Callable


def _normalize_database_url(value: str) -> str:
    if value.startswith("postgres://"):
        return "postgresql+psycopg://" + value[len("postgres://"):]
    if value.startswith("postgresql://"):
        return "postgresql+psycopg://" + value[len("postgresql://"):]
    return value


def build_persistent_banking_runtime(
    environ: dict[str, str] | None = None,
    *,
    unit_of_work_factory: Callable[..., UnitOfWork] = UnitOfWork,
) -> tuple[object, UnitOfWork, ServiceConfig]:
    """Build a persistent-only ASGI app from explicit deployment settings."""
    env = os.environ if environ is None else environ
    database_url = _normalize_database_url(env.get("VERIDIAN_BANKING_DATABASE_URL", "").strip())
    if not database_url or (database_url.startswith("sqlite") and (":memory:" in database_url or database_url == "sqlite://")):
        raise RuntimeError("VERIDIAN_BANKING_DATABASE_URL must identify durable storage; in-memory SQLite is forbidden")

    jwt_secret = env.get("VERIDIAN_JWT_SECRET", "")
    if len(jwt_secret.encode("utf-8")) < 32:
        raise RuntimeError("VERIDIAN_JWT_SECRET must contain at least 32 bytes")

    tenants = _csv_env_from(env, "VERIDIAN_ALLOWED_TENANTS")
    if not tenants or "*" in tenants:
        raise RuntimeError("VERIDIAN_ALLOWED_TENANTS must explicitly enumerate tenant IDs")

    config = ServiceConfig(
        host=env.get("VERIDIAN_BANKING_HOST", "127.0.0.1"),
        port=int(env.get("VERIDIAN_BANKING_PORT", "8090")),
        db_backend="postgres" if database_url.startswith(("postgresql:", "postgres:")) else "sqlite",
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
    uow.create_tables()
    service = PersistentBankingService(uow)
    app = create_persistent_banking_app(config, service)
    app.state.unit_of_work = uow
    return app, uow, config


def _csv_env_from(env: dict[str, str], name: str) -> tuple[str, ...]:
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
