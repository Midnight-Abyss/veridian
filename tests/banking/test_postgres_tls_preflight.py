"""Unit tests for the PostgreSQL TLS deployment preflight."""
from __future__ import annotations

from scripts.verify_banking_postgres_tls import validate_database_dsn


def test_tls_preflight_accepts_verify_full_postgres_url():
    dsn = "postgresql://user:password@db.example.test:5432/veridian?sslmode=verify-full"
    assert validate_database_dsn(dsn) == dsn


def test_tls_preflight_normalizes_sqlalchemy_psycopg_url():
    dsn = "postgresql+psycopg://user:password@db.example.test:5432/veridian?sslmode=verify-full"
    assert validate_database_dsn(dsn).startswith("postgresql://")


def test_tls_preflight_rejects_non_postgres_and_missing_database():
    for dsn in ("", "sqlite:///bank.db", "postgresql://db.example.test"):
        try:
            validate_database_dsn(dsn)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid PostgreSQL DSN was accepted")


def test_tls_preflight_rejects_duplicate_or_weak_sslmode():
    for mode in (
        "?sslmode=require",
        "?sslmode=verify-ca",
        "?sslmode=verify-full&sslmode=disable",
        "?sslmode=verify-full&sslmode=",
    ):
        dsn = "postgresql://user:password@db.example.test:5432/veridian" + mode
        try:
            validate_database_dsn(dsn)
        except ValueError as exc:
            assert "verify-full" in str(exc)
        else:
            raise AssertionError("weak or ambiguous sslmode was accepted")


def test_tls_preflight_rejects_symlink_ca_file(tmp_path):
    target = tmp_path / "real-ca.pem"
    target.write_text("test CA placeholder", encoding="utf-8")
    link = tmp_path / "ca.pem"
    link.symlink_to(target)
    dsn = (
        "postgresql://user:password@db.example.test:5432/veridian"
        f"?sslmode=verify-full&sslrootcert={link}"
    )
    try:
        validate_database_dsn(dsn)
    except ValueError as exc:
        assert "regular non-symlink" in str(exc)
    else:
        raise AssertionError("symlink CA path was accepted")
