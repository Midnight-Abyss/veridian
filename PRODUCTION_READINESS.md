# Production Readiness Assessment

**Status: NOT TIER 4 QUALIFIED — BANKING CORE**  
**Assessment scope:** public repository, default branch `main`.

## What is established
- Python and Go banking paths have debit-limit and numeric-boundary checks, tenant-bound foreign keys, double-entry balance checks, ledger-chain integrity checks and regression coverage for rollback/concurrency.
- PostgreSQL integration tests exercise tenant isolation and the restricted runtime role.
- The persistent transfer path writes account balances, transaction state, both ledger legs and a tenant-scoped `transfer.completed` outbox event in one database transaction.
- The outbox has tenant-scoped deduplication, forced PostgreSQL RLS, bounded `SKIP LOCKED` lease claims, ownership-checked acknowledgements, retry scheduling and dead-letter state.
- A synchronous dispatcher has been added: it commits claims before invoking handlers, calls handlers outside database transactions, then records delivery or retry/dead-letter state in a separate transaction. The delivery contract is at-least-once; handlers must deduplicate using the stable event ID. A real-PostgreSQL integration test now exercises a completed persistent transfer through claim, handler invocation and tenant-context delivery acknowledgement; the test uses the explicit SQLAlchemy `postgresql+psycopg` driver; the test uses the explicit SQLAlchemy `postgresql+psycopg` driver. A second integration test now exercises claim, handler and acknowledgement under the restricted `NOBYPASSRLS` role and verifies cross-tenant invisibility; exact-head CI run `49655102715` passed, including the restricted-role RLS dispatcher test, real-PostgreSQL persistent-transfer delivery test, Python validation, Go banking checks and PostgreSQL integration. New lifecycle tests cover success, handler failure, bounded dead-lettering, unhandled event types, and a simulated process crash after handler success but before acknowledgement. The crash test verifies lease-expiry redelivery with the same event ID, demonstrating at-least-once semantics; exact-head CI run `49652894213` passed, including Python lint, Bandit, mypy, deterministic vectors, chaos smoke, red-team guardrail checks, unit tests with coverage, Go banking checks and PostgreSQL restricted-role/RLS integration.
- Webhook configuration requires HTTPS, rejects URL credentials/fragments and malformed ports, bounds timeout/retry/backoff/concurrency, restricts event filters, rejects reserved or CRLF-injected headers, and disables redirects. Logs omit full endpoint URLs and raw exception messages.
- Exact-head CI run `49647658329` passed: Python `699 passed, 30 skipped`, coverage `81.79%`; Go banking and PostgreSQL integration jobs also passed. Ruff, Bandit, mypy, repository checks, deterministic vectors, auditability, chaos smoke and red-team guardrail checks passed.
- Assessed source revision: `46a07f8ef46d68bf7dddcbb4490568a6b63f0341`.

## Remaining Tier 4 gates
1. Make the persistent transactional service the authoritative application path; the default service still uses in-memory state.
2. Complete application/deployment wiring for the managed non-daemon polling worker. It now provides explicit start/stop/join lifecycle, bounded polling, explicit tenant provisioning, duplicate-tenant suppression and last-result/error visibility. Lifecycle tests now include bounded shutdown under a blocked handler, recovery after a transient tenant-provider error, and thread-safe file-backed SQLite validation. Bounded/sanitized handler-error metadata and worker lifecycle regressions passed exact-head CI run `49739014926`; the follow-up readiness-record validation passed exact-head CI run `49739279196`. Remaining gates include graceful drain under load, process restart orchestration, receiver-side idempotency, real delivery adapters, delivery observability and operational dead-letter replay. The worker is a managed component, not yet a deployed production delivery service.
3. Add DNS/IP-aware egress policy for webhook destinations and prevent DNS rebinding/redirect-based access to internal networks.
4. Complete persistent reversal support, scheduled withdrawal-limit resets and operational recovery semantics.
5. Complete the general-ledger model, including external clearing, fee revenue, interest expense and trial-balance reconciliation.
6. Add deployment/rollback, backup/restore, key rotation, production observability, incident response and independent security review.

## Release boundary
A green CI run and internally balanced ledger chains do not establish a complete bank ledger or operational banking readiness. Durable delivery and production service-path integration remain release gates.
