"""Explicit ASGI application factory for the durable banking API.

The legacy banking router is intentionally not mounted here. The caller must
supply a configured PersistentBankingService; no in-memory fallback is allowed.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import FastAPI

from .persistent_routes import create_persistent_banking_router

if TYPE_CHECKING:
    from ...config import ServiceConfig
    from ..services.persistent_banking_service import PersistentBankingService


def create_persistent_banking_app(
    config: ServiceConfig,
    service: PersistentBankingService,
) -> FastAPI:
    """Create an app exposing only authenticated, tenant-scoped durable routes."""
    if service is None:
        raise ValueError("An explicitly configured persistent banking service is required")
    application = FastAPI(
        title="Veridian Persistent Banking API",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
    )
    application.include_router(create_persistent_banking_router(config, service))
    return application
