from scripts.cloud_preflight import validate_cloud_preflight


def valid_environment():
    return {
        "DATABASE_URL": "postgresql://app:secret@db.example:5432/app?sslmode=verify-full",
        "JWT_SECRET": "a-realistic-test-secret-that-is-long-enough",
        "APP_ENV": "staging",
        "TENANT_ALLOWLIST": "tenant-a,tenant-b",
        "AWS_REGION": "ap-south-1",
    }


def test_preflight_accepts_explicit_tls_staging_configuration():
    assert validate_cloud_preflight(valid_environment()) == []


def test_preflight_rejects_missing_tls_placeholder_secrets_and_wildcard_tenants():
    env = valid_environment()
    env["DATABASE_URL"] = "postgresql://app:secret@db.example:5432/app"
    env["JWT_SECRET"] = "changeme"
    env["TENANT_ALLOWLIST"] = "*"
    errors = validate_cloud_preflight(env)
    assert any("sslmode" in error for error in errors)
    assert any("JWT_SECRET" in error for error in errors)
    assert any("TENANT_ALLOWLIST" in error for error in errors)


def test_preflight_never_echoes_secret_values():
    env = valid_environment()
    env["JWT_SECRET"] = "distinct-secret-value-which-must-not-leak"
    assert all("distinct-secret-value" not in error for error in validate_cloud_preflight(env))


def test_preflight_requires_full_certificate_and_hostname_validation():
    for query in (
        "?sslmode=require",
        "?sslmode=verify-ca",
        "?sslmode=disable",
        "?sslmode=verify-full&sslmode=disable",
    ):
        env = valid_environment()
        env["DATABASE_URL"] = "postgresql://app:secret@db.example:5432/app" + query
        assert any("verify-full" in error for error in validate_cloud_preflight(env))
