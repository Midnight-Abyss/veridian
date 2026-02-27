# Data Layer Plan

## Current
- Default backend: SQLite (`--db-backend sqlite`)
- Tenant-aware decision + audit tables
- Idempotency key: `(tenant_id, transaction_id)`

## Added in this iteration
- Repository abstraction in API runtime
- Backend selector via CLI/env:
  - `--db-backend sqlite|postgres`
  - `--db-url` for PostgreSQL DSN
- PostgreSQL repository implementation path (requires `psycopg` at runtime)

## Next
1. Add migration tooling (Alembic/Flyway equivalent).
2. Add connection pooling and retry/backoff policy.
3. Add backup/restore drills and retention automation.
4. Add load tests for concurrent writes/read patterns.
