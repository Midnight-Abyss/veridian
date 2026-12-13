"""Preflight checks for optional AWS staging deployments.

The checker validates configuration shape only; it never prints secret values,
connects to AWS, runs migrations or deploys infrastructure.
"""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse


_PLACEHOLDERS = {"changeme", "change-me", "secret", "password", "example", "placeholder"}


def validate_cloud_preflight(env: dict[str, str]) -> list[str]:
    errors: list[str] = []
    database_url = env.get("DATABASE_URL", "")
    parsed = urlparse(database_url)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
        errors.append("DATABASE_URL must be a PostgreSQL connection URL")
    else:
        sslmode = parse_qs(parsed.query).get("sslmode", [""])[0].lower()
        if sslmode not in {"require", "verify-ca", "verify-full"}:
            errors.append("DATABASE_URL must require TLS with sslmode=require or stronger")

    jwt_secret = env.get("JWT_SECRET", "")
    if len(jwt_secret) < 32 or jwt_secret.strip().lower() in _PLACEHOLDERS:
        errors.append("JWT_SECRET must be a non-placeholder secret of at least 32 characters")

    environment = env.get("APP_ENV", "").lower()
    if environment not in {"staging", "production"}:
        errors.append("APP_ENV must explicitly be staging or production")

    raw_tenants = env.get("TENANT_ALLOWLIST", "")
    tenants = [item.strip() for item in raw_tenants.split(",") if item.strip()]
    if not tenants or any("*" in tenant for tenant in tenants):
        errors.append("TENANT_ALLOWLIST must contain explicit tenant IDs and no wildcards")
    if len(set(tenants)) != len(tenants):
        errors.append("TENANT_ALLOWLIST must not contain duplicate tenant IDs")

    if env.get("CLOUD_PROVIDER", "aws").lower() == "aws":
        region = env.get("AWS_REGION", "")
        if not region or not region.replace("-", "").isalnum():
            errors.append("AWS_REGION must be explicitly configured for AWS staging")

    return errors


def main() -> int:
    import os
    errors = validate_cloud_preflight(dict(os.environ))
    if errors:
        for error in errors:
            print(f"BLOCKED: {error}")
        return 1
    print("Cloud preflight passed configuration-shape checks; deployment was not performed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
