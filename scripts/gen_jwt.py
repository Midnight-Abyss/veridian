#!/usr/bin/env python3
"""Generate HS256 JWT tokens for local/CI testing."""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import time


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def build_jwt(
    *,
    secret: str,
    issuer: str,
    audience: str,
    scopes: list[str],
    tenants: list[str],
    subject: str = "tester",
    expires_in: int = 3600,
) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": subject,
        "iss": issuer,
        "aud": audience,
        "exp": now + expires_in,
        "scope": " ".join(scopes),
        "tenants": tenants,
    }
    h = b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p = b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), f"{h}.{p}".encode("utf-8"), hashlib.sha256).digest()
    s = b64url(sig)
    return f"{h}.{p}.{s}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate an HS256 JWT for Deus Oculus local/CI use")
    parser.add_argument("--secret", required=True)
    parser.add_argument("--issuer", default="deus-oculus")
    parser.add_argument("--audience", default="deus-oculus-api")
    parser.add_argument("--subject", default="tester")
    parser.add_argument("--expires-in", type=int, default=3600)
    parser.add_argument("--scopes", default="decisions:write")
    parser.add_argument("--tenants", default="bank-a")
    args = parser.parse_args()

    scopes = [s for s in (piece.strip() for piece in args.scopes.split(",")) if s]
    tenants = [t for t in (piece.strip() for piece in args.tenants.split(",")) if t]
    if not scopes:
        raise SystemExit("at least one scope is required")
    if not tenants:
        raise SystemExit("at least one tenant is required")

    token = build_jwt(
        secret=args.secret,
        issuer=args.issuer,
        audience=args.audience,
        scopes=scopes,
        tenants=tenants,
        subject=args.subject,
        expires_in=args.expires_in,
    )
    print(token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
