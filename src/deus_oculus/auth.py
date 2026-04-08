"""Authentication and authorization for Deus Oculus.

Handles JWT validation via PyJWT and legacy API key auth with
tenant/scope/endpoint constraints.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import jwt as pyjwt

if TYPE_CHECKING:
    from .config import ServiceConfig


@dataclass(frozen=True)
class AuthContext:
    subject: str
    scopes: set[str]
    tenants: set[str]
    allowed_endpoints: set[str] | None = None


def decode_jwt(token: str, config: ServiceConfig) -> AuthContext | None:
    """Validate an HS256 JWT and return an AuthContext, or None on failure."""
    try:
        payload: dict[str, Any] = pyjwt.decode(
            token,
            config.jwt_secret,
            algorithms=["HS256"],
            issuer=config.jwt_issuer,
            audience=config.jwt_audience,
            options={
                "require": ["exp", "iss", "aud"],
                "verify_exp": True,
                "verify_iss": True,
                "verify_aud": True,
            },
        )
    except pyjwt.PyJWTError:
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


def _configured_allowed_scopes(config: ServiceConfig) -> set[str]:
    allowed = set(config.allowed_scopes)
    if not config.allow_audit_read:
        allowed.discard("audit:read")
    return allowed


def _configured_allowed_tenants(config: ServiceConfig) -> set[str]:
    return set(config.allowed_tenants)


def apply_auth_constraints(ctx: AuthContext, config: ServiceConfig) -> AuthContext:
    """Intersect token grants with server-configured allowlists."""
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


def build_legacy_auth_context(config: ServiceConfig) -> AuthContext | None:
    """Build auth context for legacy API key, or None if not enabled."""
    if not config.enable_legacy_api_key:
        return None

    scopes = set(config.legacy_api_key_allowed_scopes)
    if not config.allow_audit_read:
        scopes.discard("audit:read")
    tenants = set(config.legacy_api_key_allowed_tenants)

    from .config import _normalized_legacy_endpoint_restrictions
    allowed_endpoints = _normalized_legacy_endpoint_restrictions(config)

    if not config.api_key or not scopes or not tenants:
        raise RuntimeError(
            "legacy API key auth requires api_key, legacy_api_key_allowed_scopes, "
            "and legacy_api_key_allowed_tenants to be configured"
        )

    return AuthContext(
        subject="legacy-api-key",
        scopes=scopes,
        tenants=tenants,
        allowed_endpoints=allowed_endpoints or None,
    )
