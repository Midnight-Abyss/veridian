"""Preflight the persistent banking PostgreSQL TLS connection.

This is an operator-run check. It does not migrate schemas or mutate banking
records. The DSN and any credential material are never printed.
"""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlunsplit


def validate_database_dsn(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("VERIDIAN_BANKING_DATABASE_URL is required")
    dsn = value.strip()
    if dsn.startswith("postgresql+psycopg://"):
        dsn = "postgresql://" + dsn[len("postgresql+psycopg://"):]
    parsed = urlsplit(dsn)
    if parsed.scheme != "postgresql" or not parsed.hostname or not parsed.path.strip("/"):
        raise ValueError("A PostgreSQL URL with host and database name is required")
    params = parse_qs(parsed.query, keep_blank_values=True)
    modes = params.get("sslmode", [])
    if len(modes) != 1 or modes[0] != "verify-full":
        raise ValueError("PostgreSQL TLS preflight requires exactly one sslmode=verify-full")
    root_certs = params.get("sslrootcert", [])
    if len(root_certs) > 1 or (root_certs and not root_certs[0].strip()):
        raise ValueError("sslrootcert must be supplied at most once and cannot be blank")
    if root_certs:
        cert_path = Path(root_certs[0]).expanduser()
        try:
            metadata = cert_path.lstat()
        except OSError as exc:
            raise ValueError("Configured PostgreSQL CA certificate file is unavailable") from None
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
            raise ValueError("Configured PostgreSQL CA certificate must be a regular non-symlink file")
        if not os.access(cert_path, os.R_OK):
            raise ValueError("Configured PostgreSQL CA certificate is not readable")
    return dsn


def verify_connection(dsn: str) -> dict[str, str]:
    import psycopg

    connection = psycopg.connect(dsn, connect_timeout=5)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT ssl, version, cipher FROM pg_stat_ssl WHERE pid = pg_backend_pid()"
            )
            row = cursor.fetchone()
        if not row or row[0] is not True:
            raise RuntimeError("PostgreSQL connection is not using TLS")
        if row[1] not in ("TLSv1.2", "TLSv1.3") or not isinstance(row[2], str) or not row[2]:
            raise RuntimeError("PostgreSQL negotiated an unsupported TLS protocol or cipher")
        return {"tls_version": row[1], "cipher": row[2]}
    finally:
        connection.close()


def main() -> int:
    try:
        dsn = validate_database_dsn(os.environ.get("VERIDIAN_BANKING_DATABASE_URL", ""))
        result = verify_connection(dsn)
    except Exception as exc:
        print(f"POSTGRES_TLS_PREFLIGHT_FAILED:{type(exc).__name__}", file=sys.stderr)
        return 1
    print(f"POSTGRES_TLS_PREFLIGHT_OK:{result['tls_version']}:{result['cipher']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
