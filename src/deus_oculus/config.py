"""Service configuration for Deus Oculus.

Centralizes all configuration parsing, validation, and environment
variable handling in one reviewable location.
"""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class ServiceConfig:
    host: str = "0.0.0.0"  # nosec B104 — intentional bind-all for containerised deployment; operators override via --host / DEUS_OCULUS_HOST
    port: int = 8080
    db_path: str = "deus_oculus.db"
    db_backend: str = "sqlite"
    db_url: str = ""
    default_ai_enforcement: bool = False
    rate_limit_per_minute: int = 120
    jwt_secret: str = ""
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
    onnx_model_path: str = ""  # Path to ONNX model file; if empty, uses HeuristicModelBackend
    redis_url: str = ""  # Redis URL for distributed rate limiting; if empty, uses in-memory


_DEV_SECRETS = frozenset({"dev-jwt-secret", "dev-api-key", ""})

VALID_LEGACY_ENDPOINTS = frozenset(
    {
        "GET /v1/decisions",
        "GET /v1/decisions/recent",
        "GET /v1/audit/recent",
        "POST /v1/decisions",
        "POST /v1/decisions/batch",
    }
)


def _split_csv_items(raw_value: str) -> tuple[str, ...]:
    items = [part.strip() for part in raw_value.replace(";", ",").split(",")]
    return tuple(item for item in items if item)


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _normalized_legacy_endpoint_restrictions(config: ServiceConfig) -> set[str]:
    return {item.strip() for item in config.legacy_api_key_allowed_endpoints if item.strip()}


def validate_service_config(config: ServiceConfig) -> None:
    """Validate configuration constraints and raise RuntimeError on violations."""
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

    # Enforce minimum JWT secret length for non-dev secrets (RFC 7518 §3.2 recommends ≥32 bytes for HS256)
    if config.jwt_secret not in _DEV_SECRETS and len(config.jwt_secret.encode()) < 32:
        raise RuntimeError(
            f"jwt_secret is only {len(config.jwt_secret.encode())} bytes — "
            "DEUS_OCULUS_JWT_SECRET must be at least 32 bytes for HS256 (RFC 7518 §3.2)"
        )

    invalid_legacy_endpoints = sorted(_normalized_legacy_endpoint_restrictions(config) - VALID_LEGACY_ENDPOINTS)
    if invalid_legacy_endpoints:
        raise RuntimeError(
            "legacy_api_key_allowed_endpoints must enumerate supported protected endpoints exactly; "
            f"invalid values: {', '.join(invalid_legacy_endpoints)}"
        )

    # Validate legacy auth context is buildable if enabled
    if config.enable_legacy_api_key:
        from .auth import build_legacy_auth_context

        build_legacy_auth_context(config)


def check_dev_secrets(config: ServiceConfig) -> list[str]:
    """Return warnings for insecure default secrets. Call at startup."""
    warnings: list[str] = []
    if config.jwt_secret in _DEV_SECRETS:
        warnings.append("WARNING: jwt_secret is empty or uses a dev default — set DEUS_OCULUS_JWT_SECRET for production")
    elif len(config.jwt_secret.encode()) < 32:
        warnings.append(
            f"WARNING: jwt_secret is only {len(config.jwt_secret.encode())} bytes — "
            "recommended minimum is 32 bytes for HS256 (RFC 7518 §3.2)"
        )
    if config.enable_legacy_api_key and config.api_key in _DEV_SECRETS:
        warnings.append("WARNING: api_key is empty or uses a dev default — set DEUS_OCULUS_API_KEY for production")
    return warnings


def parse_args() -> ServiceConfig:
    """Parse CLI arguments and environment variables into ServiceConfig."""
    parser = argparse.ArgumentParser(description="Run Deus Oculus HTTP decision service")
    parser.add_argument("--host", default="0.0.0.0")  # nosec B104 — intentional; containers expose via ingress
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
    validate_service_config(config)
    return config
