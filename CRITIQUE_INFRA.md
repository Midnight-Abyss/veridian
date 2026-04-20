# CRITIQUE: Infrastructure, Observability & Deployment Readiness
**Reviewer:** Elena Vasquez — Platform Engineering Lead
**Date:** 2026-04-20

---

## Executive Verdict

| Component | Status | Notes |
|-----------|--------|-------|
| Rate Limiting | 🟡 Medium | In-memory only; Redis available but not default |
| Metrics | 🟢 Good | Prometheus format, thread-safe |
| Health Endpoints | 🟢 Good | /health and /ready wired correctly |
| Graceful Shutdown | 🟢 Good | Signal handling present |
| Connection Pooling | 🟡 Medium | SQLite WAL is good; Postgres pool is a stub |
| Docker/K8s | 🟢 Good | Present and documented |

**This is a production-quality baseline. A few gaps that matter at scale.**

---

## Critical Issues

### 🔴 CRITICAL-1: In-Memory Rate Limiter Cannot Share State Across Multiple Instances

```python
class TenantRateLimiter:
    _tenant_windows: dict[str, _TenantRateWindow] = {}  # per-process only
```

If you run 3 Kubernetes replicas, each has independent limits → attackers can hammer with 3x the rate by targeting different pods.

**Fix:** Default to Redis-backed rate limiter when `REDIS_URL` env is set. Current code accepts Redis URL but defaults to in-memory.

### 🟡 MEDIUM-2: PostgreSQL connection pool is a stub

The `PostgresDecisionRepository` accepts a `db_url` but there's no actual connection pooling. Every operation creates a new connection:

```python
def get_by_transaction_id(self, tenant_id, transaction_id):
    with psycopg.connect(self._db_url) as conn:  # new connection per call
```

At 1000 req/s this creates 1000 connections/second. PostgreSQL default max is 100.

**Fix:** Use `psycopg3` connection pool or `asyncpg`.

### 🟡 MEDIUM-3: No request timeout/deadline propagation

The HTTP handler has no per-request timeout. If the AI inference or DB call hangs, the request blocks forever (well, `ThreadingHTTPServer` will eventually OOM).

**Fix:** Add deadline propagation:
```python
deadline = start_time + 5.0  # 5s max per request
if time.monotonic() > deadline:
    self._respond_error(..., "request_deadline_exceeded")
    return
```

### 🟡 MEDIUM-4: WAL mode doesn't solve write contention at high throughput

SQLite WAL allows concurrent reads but writes are serialized. At high throughput, you will see `SQLITE_BUSY` errors.

**Fix:** Consider moving to PostgreSQL for multi-tenant production.

---

## What's Working Well

### 🟢 GOOD-1: Structured error hierarchy is excellent

`RepositoryTransientError`, `RepositoryUnavailableError`, `RepositoryConflictError` — each maps cleanly to an HTTP status code. This makes the handler code clean and predictable.

### 🟢 GOOD-2: Idempotency replay with exponential-ish backoff

```python
for attempt in range(IDEMPOTENT_REPLAY_ATTEMPTS):
    existing = repo.get_by_transaction_id(...)
    if existing is not None:
        return existing
    if attempt < IDEMPOTENT_REPLAY_ATTEMPTS - 1:
        time.sleep(IDEMPOTENT_REPLAY_DELAY_S)  # 20ms fixed delay
```

Fixed delay doesn't help much — should be exponential. But the pattern is correct.

### 🟢 GOOD-3: Prometheus metrics naming and format is correct

`deus_oculus_http_requests_total{method, path, status}` — standard naming, correct counter type.

---

## Recommendations

1. **Redis-backed rate limiter** should be the default, not opt-in
2. **Postgres connection pool** before any multi-tenant prod deployment
3. **Per-request deadline** of 5s with proper HTTP 504 response
4. **Consider async** (`FastAPI` or `Hono` on Bun) for better concurrency at high throughput
