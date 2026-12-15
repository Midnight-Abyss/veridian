# Veridian Upgrade Roadmap

## Objective
Build a defensible banking/fraud prototype with correct authorization, durable ledger semantics and auditable transaction processing. Do not describe it as production-grade until persistence, controls and compliance evidence are independently validated.

## Priority map (each tier ordered easiest → hardest)

### P0 — Security and financial invariants
1. Enforce signed JWT validation, exact CORS origins and production TLS/database requirements. **Done.**
2. Enforce route-level read/write scopes and tenant-plus-subject account ownership. **Implemented and verified by CI.**
3. Derive account ownership from signed claims rather than request-body fields. **Done.**
4. Add tests for cross-subject and cross-tenant access, scope separation and raw-secret rejection. **Implemented and verified by CI.**
5. Reject cross-tenant reversal references and attempts to reassign a persisted transaction's tenant through repository updates. **Implemented and verified by CI.**
6. Reject non-finite transaction and transfer amounts before persistence or balance mutation; require Decimal inputs at the persistent transfer boundary. **Implemented with NaN, ±Infinity and non-Decimal regression coverage.**
7. Keep account and transaction services out of production use until durable transactional persistence is enabled.
8. Add authentication, scope checks, and signed tenant context to the standalone FastAPI banking router before mounting or exposing it. **A dedicated opt-in ASGI app factory now mounts only the durable JWT/tenant-protected routes; default ASGI and legacy router remain unchanged.**

### P1 — Ledger correctness
1. Add tenant identity to persisted customers, accounts, transactions and ledger entries; scope repository reads/updates and transaction idempotency by tenant. **Implemented; PostgreSQL migrations and database constraints are verified in CI.**
2. Implement atomic database-backed transfers with deterministic account locking, idempotent replay, balanced ledger entries and rollback on partial failure. **Implemented in `PersistentBankingService`; CI tests cover commit and rollback behavior.**
3. Wire Python banking services and Go banking handlers to the durable repositories with authenticated tenant context. **Not yet implemented.**
4. Add route-level authentication and tenant authorization to `banking/api/routes.py`; its current handlers use a process-global service registry and accept no authenticated tenant context. A separate opt-in `persistent_routes.py` adapter now protects durable account reads and transfers with JWT scopes and tenant claims; the legacy router remains unmounted.
5. Make all deposit, withdrawal, fee, reversal and administrative account operations use the same database transaction boundary.
6. Add crash-recovery and reconciliation tests for process termination and uncertain commit outcomes.
7. Add database-enforced tenant constraints/RLS and tenant-aware uniqueness at every repository boundary.

### P2 — Compliance and operations
1. Add auditable administrative actions and segregation of duties.
2. Add AML/CTR/SAR rule provenance and case-management workflow.
3. Add key rotation, secret-manager integration and structured security events.
4. Add operational SLOs, backup/restore validation and incident response procedures.

### P3 — Advanced intelligence
1. Calibrate fraud scoring against versioned datasets and documented error rates.
2. Add explainable decisions, model drift monitoring and human review.
3. Add standards-compliant external payment rails only after core ledger gates pass.

## Current maturity boundary

The tenant-aware SQLAlchemy schema, tenant-scoped repository methods, tenant-aware in-memory transaction propagation and the standalone `PersistentBankingService` transfer path are implemented. PostgreSQL migrations, tenant idempotency constraints, audit actor persistence, transfer commit and rollback behavior are covered by CI. The new opt-in persistent banking API adapter exposes only tenant-scoped account reads and transfers through `PersistentBankingService`; `create_persistent_banking_app` provides a dedicated ASGI factory that mounts only those routes. It is not mounted by the default decisioning ASGI app. The legacy banking router and Go banking server still use in-memory service state and are not yet wired to the durable repositories. The separate FastAPI banking router (`banking/api/routes.py`) is not mounted by `asgi.create_app`; its handlers currently use a mutable process-global service registry and have no authentication, scope enforcement, or tenant context. It must remain unmounted until those controls are implemented and tested. No production financial processing is approved by these changes.

## Non-linear implementation workflow
Treat authorization and ledger invariants as release gates. While durable persistence is being built, continue independent compliance, testing and observability slices. Never relax account ownership or idempotency checks to unblock integration.

## Exit criteria
Cross-tenant access is denied, all state changes are idempotent and atomic, ledger reconciliation is reproducible, and every privileged action has attributable audit evidence.


## Completed implementation slice — tenant-scoped customer identity

- [x] Replace globally unique customer email with a database-enforced unique key on `(tenant_id, email)`.
- [x] Add a tenant-scoped email lookup to the customer repository.
- [x] Add regression coverage proving separate tenants can use the same email while duplicates within one tenant are rejected.
- [x] Add a PostgreSQL integration regression proving identical emails are accepted across tenants but rejected within the same tenant; the test runs after the CI migration step.
- [ ] Apply Alembic migration `005_tenant_scoped_customer_email` to any deployed database before enabling this behavior there.


## Persistent-only banking deployment entrypoint (implemented)

- Added `veridian-persistent-bank`, a separate ASGI entrypoint that mounts only the authenticated, tenant-scoped durable banking routes.
- Startup fails closed unless `VERIDIAN_BANKING_DATABASE_URL`, a 32-byte `VERIDIAN_JWT_SECRET`, and an explicit non-wildcard `VERIDIAN_ALLOWED_TENANTS` list are supplied.
- In-memory SQLite URLs are rejected. PostgreSQL URLs are normalized to SQLAlchemy's psycopg 3 dialect; install the `postgres` extra for PostgreSQL deployments.
- The entrypoint does not seed demo accounts, does not mount the legacy in-memory bank server, and disables interactive API documentation.
- This is an explicit deployment path, not a migration of the existing demo bank server or the decisioning ASGI app. Database migrations, TLS/reverse-proxy policy, secrets provisioning, tenant onboarding and end-to-end operational validation remain deployment requirements.

Example environment contract (values must be supplied by the operator):

```sh
VERIDIAN_BANKING_DATABASE_URL='postgresql://USER:PASSWORD@DB_HOST:5432/DB_NAME' \
VERIDIAN_JWT_SECRET='(at least 32 random bytes)' \
VERIDIAN_ALLOWED_TENANTS='tenant-a,tenant-b' \
veridian-persistent-bank
```


## Implementation update — 2026-12-13 (persistent database URL allowlist)

- The persistent banking entrypoint now accepts only PostgreSQL URLs with an explicit host and database name, or absolute file-backed SQLite URLs.
- Relative SQLite paths, in-memory SQLite, unsupported SQLAlchemy dialects, hostless PostgreSQL URLs, and SQLite query/fragment parameters are rejected before engine construction.
- The selected backend is derived from the validated URL rather than treating every non-PostgreSQL dialect as SQLite.
- Added deployment-boundary regression tests for unsupported and non-durable URLs.


## Implementation update — 2026-12-13 (persistent server typing and CI repair)

- The persistent banking runtime now accepts the general read-only `Mapping[str, str]` environment contract and exposes its concrete FastAPI application type, resolving the mypy errors in the deployment entrypoint.
- Import placement follows the repository's Ruff type-checking import policy.
- Unsupported and non-durable database URLs now return a consistent durable-storage rejection message, preserving the existing deployment-boundary test contract.
- Validation: CI run 344 passed Ruff, Bandit, mypy, repository checks, golden vectors, auditability, chaos, red-team guardrail, unit/coverage tests, PostgreSQL migrations/integration, and Go banking checks.


## Implementation update — 2026-12-13 (tenant allowlist validation)

- The persistent banking entrypoint now rejects duplicate tenant IDs, malformed identifiers, path-like values and allowlists larger than 100 entries.
- This prevents ambiguous deployment configuration and keeps tenant identity values within a bounded, explicit syntax.
- Existing explicit tenant allowlisting and JWT tenant-claim enforcement remain unchanged.


## Implementation update — 2026-12-14 (persistent ASGI lifecycle)

- The opt-in persistent banking ASGI app now disposes its SQLAlchemy engine on application shutdown, including deployments that import the ASGI app rather than using the module's CLI entrypoint.
- Added a deployment-boundary regression test for shutdown cleanup. This does not mount the persistent app into the default decisioning service or authorize production financial processing.


## Cloud experimentation plan — 2026-12-14

A project-specific alternatives matrix and prioritized, non-linear implementation path is maintained in [docs/EXPERIMENTAL_ALTERNATIVES.md](docs/EXPERIMENTAL_ALTERNATIVES.md). The plan separates low-risk local contract work, opt-in cloud prototypes, and production-only validation. No paid AWS resources or external provider accounts were provisioned as part of this planning commit. Local/offline behavior remains the baseline; provider migrations require parity tests and explicit operational approval.


## Cloud experiment implementation — 2026-12-14

- Added a non-deploying cloud preflight checker for PostgreSQL TLS, JWT secret shape, explicit tenant allowlist and AWS region. It reports only failed check names and never prints secrets, connects to AWS or deploys resources.


## Implementation update — 2026-12-14 (legacy Go banking production block)

- Reconnaissance confirmed `cmd/bank/server.New` constructs in-memory account and ledger services; the Go server does not use the PostgreSQL URL for durable banking state.
- Production startup is now explicitly rejected by the legacy Go configuration loader. The existing separately validated `veridian-persistent-bank` ASGI entrypoint remains the only candidate for durable banking deployment, subject to its own deployment gates.
- Replaced the legacy Docker image with a multi-stage, non-root runtime image.
- Replaced the default Compose stack (hardcoded PostgreSQL credentials, weak JWT fallback and publicly published database port) with an explicitly profiled local demo bound to loopback and requiring an operator-supplied development JWT secret. The unused PostgreSQL container was removed to avoid implying persistence.
- This is a safety block and deployment hygiene improvement, not production enablement. The legacy Go API remains an in-memory demo.


## Implementation update — 2026-12-14 (migration-gated persistent banking startup)

- Reconnaissance found that the persistent-only ASGI entrypoint called SQLAlchemy `create_all()` at startup. That can create missing tables but does not apply Alembic data migrations, RLS/policy changes or ordered schema transformations.
- Removed automatic table creation from the persistent banking startup path. Startup now requires the database's `alembic_version` to match the current revision `005_tenant_scoped_customer_email`; missing or stale migration state fails closed.
- Added regression coverage for absent, stale and current migration revisions. Operators must run and verify Alembic migrations before starting the service; application startup no longer mutates the schema.
- This does not prove production PostgreSQL RLS behavior, backups or restore. Those remain release gates.


## Implementation update — 2026-12-14 (persistent banking production boundary)

- Persistent banking startup now accepts PostgreSQL via psycopg v3 only; SQLite remains limited to isolated tests and local development.
- Startup requires an explicit encrypted PostgreSQL `sslmode` (`require`, `verify-ca`, or `verify-full`) and the exact Alembic head revision. The runtime does not create tables or seed demo data.
- Persistent account reads now require the JWT subject to match the account's customer ID within the authorized tenant. Transfers enforce the same source-customer ownership check inside the database Unit of Work, including idempotent replay and concurrent-conflict resolution.
- Added regression coverage for same-tenant cross-customer reads/transfers, SQLite rejection, TLS mode requirements and migration gates. README now documents the subject-to-customer contract and separate demo/persistent startup paths.
- Validation: all three Veridian CI jobs passed on code commit `105c9ac8d376ba6d60137d7099929f5c28c42e37` (run 49346358407), including Go banking checks and PostgreSQL migration/integration tests. The later README-only commit is separately queued for CI.
- Still blocked: live deployment secrets, certificate/CA validation in the target environment, actual tenant onboarding, backup/restore drills, distributed rate limiting, monitoring, and operational failover. The prototype remains unapproved for real funds.


## Implementation update — 2026-12-14 (PostgreSQL server identity validation)

- Tightened the persistent banking database boundary from encrypted transport alone to `sslmode=verify-full`.
- `require` encrypts traffic but does not authenticate the database server certificate; `verify-ca` validates the CA chain but does not validate the hostname. Both are now rejected.
- Operators must provision a trusted CA bundle through the libpq certificate configuration and use a hostname matching the database certificate. No database connection or production deployment was performed by this change.


### Current persistent runtime contract clarification — 2026-12-14

The persistent-only banking runtime now rejects all SQLite URLs, including file-backed SQLite, and requires PostgreSQL with `sslmode=verify-full`. The earlier URL-allowlist note describing absolute file-backed SQLite applies only to an intermediate development checkpoint and is superseded by the current persistent-server boundary. Provision the CA trust bundle through libpq configuration before attempting a real connection.


## Implementation update — 2026-12-14 (consistent database TLS preflight)

- Aligned the persistent Python runtime, optional cloud preflight and Go configuration validator on `sslmode=verify-full`.
- The cloud preflight rejects `require`, `verify-ca`, missing values and duplicate `sslmode` parameters; the Go validator now parses the query parameter rather than relying on substring matching.
- Updated the deployment example and README to require CA-chain and hostname validation.
- The legacy Go banking server remains explicitly blocked from production because its account and ledger state is in-memory. This TLS policy does not change that release gate.


## Implementation update — 2026-12-14 (PostgreSQL TLS deployment preflight)

- Added an operator-run preflight that validates a PostgreSQL DSN, requires one exact `sslmode=verify-full`, rejects duplicate/blank SSL mode parameters, and validates an explicitly configured CA file.
- The connection check uses psycopg, confirms the active backend session is encrypted, and accepts TLS 1.2/1.3 only. Output is limited to protocol and cipher; the DSN and credentials are not logged.
- Unit tests cover DSN normalization, weak/duplicate SSL modes, and symlink CA rejection.
- This is a host-side preflight, not evidence of a live database connection in this environment. Backup/restore, failover, monitoring and actual deployment qualification remain open.


## Implementation update — 2026-12-15 (tenant selector substitution regression)

- Added persistent banking API regression coverage proving that a valid tenant-A JWT cannot select tenant B by changing only the `X-Tenant-Id` header.
- Added explicit coverage for a missing tenant selector.
- The current route already rejects both conditions through its JWT tenant-membership check and required-header validation; this change locks those behaviors into API-level tests.
- Repository/domain tenant isolation tests remain separate and continue to cover cross-tenant account, transaction, ledger and reversal references.


## Demo server exposure hardening (2026-12-15)

- The legacy in-memory demo banking server now binds to 127.0.0.1 by default and rejects non-loopback or ambiguous bind addresses. This prevents accidental LAN/WAN exposure of demo endpoints that use static demo PINs and do not implement a complete remote authorization boundary.
- Added regression coverage for loopback default and rejection of wildcard, external, hostname and IPv6 bind inputs.
- This is containment, not production authentication. The demo server remains an in-memory demonstration service; use the separate persistent banking runtime for tenant-authorized API validation. Wildcard CORS and demo credentials remain unsuitable for production even on a loopback-bound service.


## Implementation update — 2026-12-15 (legacy demo request-body bounds)

- The loopback-only in-memory demo server now rejects malformed, negative, oversized and overlong Content-Length values before reading request bodies.
- JSON request bodies are capped at 64 KiB; short reads are rejected, and malformed framing closes the connection to avoid treating unread body bytes as a subsequent request.
- Added regressions for invalid/oversized lengths, bounded valid JSON and truncated bodies.
- This is resource/framing hardening for the demo endpoint only. It does not add remote authentication, remove wildcard CORS, or make the in-memory server suitable for production.


## Implementation update — 2026-12-15 (tenant-scoped in-memory transaction reads)

- Added explicit get_transaction_for_tenant and list_transactions_for_tenant methods to the legacy in-memory transaction service. Both require a non-empty tenant identifier; single-record reads return the same not-found error for absent and cross-tenant IDs.
- Account transaction listings verify the account's tenant before returning records and enforce a bounded integer limit (1–500).
- Added regression coverage for cross-tenant reads, cross-tenant account listing, missing tenant identifiers and invalid limits.
- Boundary: existing legacy HTTP handlers are still unmounted and continue to lack authenticated tenant context. These service methods do not make the legacy router safe to expose and do not replace the persistent-only API. Route wiring remains a separate release gate.


## Implementation update — 2026-12-15 (tenant-scoped in-memory ledger reads)

- Added explicit tenant-scoped APIs for account ledger entries, transaction legs, account balances and statements in the in-memory ledger service.
- Reads filter on the persisted ledger entry tenant identity, including the case where account IDs and transaction IDs collide across tenants in the in-memory adapter.
- Tenant identifiers are mandatory; statement limits are constrained to 1–500. Legacy unscoped methods remain for compatibility and must not be mounted in authenticated multi-tenant routes.
- Added regression tests proving same-ID cross-tenant ledger entries and balances are isolated, plus missing-tenant and limit validation.
- This is additive adapter hardening. It does not make the legacy global ledger APIs safe for external exposure, nor does it replace PostgreSQL repository/RLS enforcement.


### CI correction — tenant-scoped ledger reads

- The first validation pass identified a Ruff TC004 issue: Decimal was imported only under TYPE_CHECKING but the new tenant-scoped balance calculation instantiates it at runtime.
- Moved Decimal to the runtime import section. No tenant filtering semantics changed; CI rerun is required.

## Implementation update — 2026-12-15 (PostgreSQL tenant row-level security)

- Added Alembic migration `006_banking_tenant_rls` enabling and forcing PostgreSQL RLS on `customers`, `accounts`, `transactions` and `ledger_entries`. Policies use transaction-local `veridian.tenant_id` for both row visibility and write checks; absent context matches no rows and rejects writes.
- `UnitOfWork.begin(tenant_id=...)` now sets the tenant GUC with `set_config(..., true)` inside the transaction. The persistent banking service propagates the authenticated tenant into every Unit of Work boundary. PostgreSQL Unit of Work calls without a valid tenant now fail closed.
- Persistent startup requires schema revision `006_banking_tenant_rls`. CI provisions a distinct `NOSUPERUSER NOBYPASSRLS` runtime role and adds real PostgreSQL tests for cross-tenant read filtering, write rejection, missing context and tenant-context requirements.
- **Operational requirement:** do not run the application with a superuser or `BYPASSRLS` role. The migration role and runtime role must be distinct. The audit-log and dispute tables are not included in this RLS migration because they lack tenant ownership columns and are not exposed by the persistent API; they remain separate release gates before those capabilities are exposed.
- No production database was migrated and no real financial service was deployed by this change.
- Added a persistent-startup role check: PostgreSQL startup now refuses the active database role if `rolsuper` or `rolbypassrls` is true. Integration tests verify that the restricted runtime role passes schema verification and a superuser role is rejected.


## Implementation update — 2026-12-15 (dispute tenant row-level security)

- Added the missing durable `disputes` table and its indexes, then enabled and forced RLS in Alembic migration `007_dispute_tenant_rls`.
- Because dispute records do not carry a duplicated tenant column, the policy derives ownership through both referenced customer and transaction records. Both must belong to the active transaction-local tenant context for reads and writes.
- Persistent startup now requires migration revision `007_dispute_tenant_rls`; stale databases fail closed until the migration is applied.
- Added PostgreSQL integration coverage for cross-tenant dispute visibility and cross-tenant customer-reference rejection, and extended the forced-RLS table assertion.
- Audit logs remain outside the RLS boundary: their entity references are polymorphic and cannot safely derive tenant ownership without a deliberate schema/data migration. Do not expose audit-log capabilities without that authorization review.
- This migration has not been applied to a production database. Runtime roles must retain the non-superuser, non-BYPASSRLS contract.


## Implementation update — 2026-12-15 (versioned audit-entry integrity)

- Added the previously missing durable `audit_logs` table and migration `008_audit_hash_v2`; existing rows retain version 1 and new rows are written with version 2.
- Version-2 hashes now cover the persisted timestamp, actor, entity, action, previous/new state, client metadata, record ID and previous hash using deterministic canonical JSON.
- Integrity verification now recomputes version-2 hashes and validates the complete previous-hash chain. Legacy version-1 rows retain chain-link and hash-format checks only because their original hash input did not include all persisted fields and used a separately sampled timestamp; they cannot be retroactively upgraded without an external trusted source.
- PostgreSQL appenders acquire a transaction-scoped advisory lock before reading the chain head, preventing concurrent writers from extending the same head in separate transactions.
- Added regressions for payload and hash tampering. Persistent startup now requires schema revision `008_audit_hash_v2`.
- Audit-log tenant authorization remains a separate release gate; this change improves tamper detection but does not make audit-log queries tenant-scoped.


## Implementation update — 2026-12-15 (audit-log tenant ownership and RLS)

- Added explicit `tenant_id` ownership to persisted audit-log records and included it in the canonical version-2 hash payload.
- Added Alembic migration `009_audit_log_tenant_rls`, which backfills pre-existing rows to the isolated `legacy` tenant, enables and forces RLS, and uses the transaction-local tenant GUC for read and write enforcement.
- PostgreSQL audit repository writes now require an explicit tenant ID; SQLite-only repository tests retain the isolated legacy default.
- Persistent startup now requires migration revision `009_audit_log_tenant_rls`.
- Added PostgreSQL integration coverage for cross-tenant audit visibility and write rejection, and included `audit_logs` in the forced-RLS table assertion.
- Audit records are not exposed by the persistent HTTP API. This migration establishes database isolation for repository use; route-level authorization and audit actor attribution remain separate requirements.


### Audit tenant identifier validation

- The audit repository now enforces the same bounded tenant identifier syntax as the persistent server configuration before writing records.
- Added regression coverage for blank, path-like, slash-containing and overlength tenant identifiers, plus tampering of the persisted tenant identity after hash creation.


## Implementation update — 2026-12-15 (decision audit-event tenant RLS)

- The final audit-store review distinguished `audit_logs` from the decision service's separate `audit_events` table. The latter already carried `tenant_id` and `actor_sub`, but its PostgreSQL access was protected only by query predicates; it was not covered by database RLS.
- Added migration `010_audit_events_tenant_rls` to ENABLE and FORCE RLS on `audit_events`, using the transaction-local `veridian.tenant_id` for both row visibility and write checks.
- Updated the PostgreSQL decision repository to set the tenant context inside each transaction before audit-event reads or writes. The transaction-local setting is cleared automatically when the transaction ends.
- Persistent banking startup now requires the exact migration head `010_audit_events_tenant_rls`. Added real-PostgreSQL integration coverage for cross-tenant audit-event reads and writes, and included `audit_events` in the forced-RLS schema assertion.
- Corrected the PostgreSQL integration fixture so it no longer drops Alembic-managed `decisions` and `audit_events` tables during teardown.
- This hardens database tenant isolation. It does not make the hash-chained `audit_logs` and decision `audit_events` a single unified audit ledger, nor does it provide external tamper anchoring. Legacy/superuser database roles must not be used by the runtime.

- The restricted-runtime integration run also exposed the separate PostgreSQL sequence privilege needed by the serial `audit_events.id`; the CI role now receives `USAGE, SELECT` on that sequence. A repository-level integration test verifies that the decision repository sets tenant context for both audit-event writes and reads, rather than relying only on a SQLAlchemy-level RLS test.

- Final repository-boundary correction: `PostgresDecisionRepository` no longer attempts `CREATE TABLE IF NOT EXISTS` at runtime. It now requires the exact Alembic head `010_audit_events_tenant_rls` at initialization, preventing the application identity from needing schema-creation privileges or bypassing migration-controlled RLS setup. PostgreSQL test doubles now model the migration-head check and transaction-local tenant setting.

## Implementation update — 2026-12-15 (bounded API rate-limit state)

- Added a hard ceiling of 10,000 active per-IP rate-window records.
- Expired entries are reclaimed before admitting a new IP when the table is full; if all entries remain active, new IPs receive HTTP 503 rather than causing unbounded in-memory state growth.
- Added tests for both capacity rejection and expired-entry reclamation.
- This is an in-process per-instance limiter; it is not a distributed rate limiter and does not replace edge-level connection controls.


## Implementation update — 2026-12-15 (single-document JSON request framing)

- The legacy Go banking handlers now decode exactly one JSON document per request. A second JSON value, trailing scalar, malformed trailing bytes, or truncated trailing value is rejected instead of silently ignored after the first decoded object.
- Applied consistently to account creation, transfers, deposits and withdrawals.
- Added table-driven regression coverage for valid JSON, trailing whitespace, concatenated objects, scalar suffixes, garbage, empty bodies and truncated trailing JSON.
- The existing 1 MiB request-body cap remains in force. This change tightens message framing; it does not make the legacy in-memory banking server suitable for production financial processing.


## Implementation update — 2026-12-15 (strict JSON object semantics and complexity bounds)

- Banking request decoding now rejects duplicate object keys at every nesting level, avoiding ambiguous last-key-wins interpretation across components.
- Added independent 1 MiB body, 64-level nesting and 100,000-token limits inside the decoder, in addition to the HTTP middleware's body ceiling.
- Added regressions for duplicate root/nested keys, excessive nesting, token counts and oversized direct-handler bodies.
- These checks harden the Go in-memory demo API request boundary; they do not change the production maturity boundary or make its in-memory ledger durable.


## Implementation update — 2026-12-15 (JSON object root enforcement)

- The banking command decoder now requires a JSON object at the document root; JSON null, arrays, scalars and empty bodies are rejected before typed decoding.
- Added regression coverage for each non-object root shape. Existing single-object, duplicate-key, nesting, token and byte limits remain in force.


## Implementation update — 2026-12-15 (strict UTF-8 request decoding)

- The banking JSON request boundary now rejects invalid UTF-8 before token scanning and typed decoding. Go's standard JSON decoder otherwise replaces malformed UTF-8 sequences with the Unicode replacement character, which can make the accepted representation differ from the submitted bytes.
- Added a regression with an invalid byte inside a JSON string.
- This supplements duplicate-key, depth, token-count, and body-size validation; it does not change the API's JSON schema or provide durable banking storage.


### Ledger hash contract v2

- Added migration `011_ledger_hash_v2`; existing ledger rows retain hash version 1 and are not rewritten.
- New in-memory and persistent ledger entries use deterministic version-2 hashes binding entry ID, tenant, transaction, account, entry type, amount, currency, before/after balances, UTC timestamp, description, metadata, and predecessor hash.
- Ledger repositories round-trip the hash version so historical rows continue to verify under their original contract.
- Added tamper-detection coverage for material fields and compatibility coverage for version-1 entries. The new migration is now the required persistent startup head.


### Tenant-bound relational integrity

- Added migration `012_tenant_bound_foreign_keys` to bind customer, account, transaction, reversal, and ledger relationships to matching tenant IDs at the database layer.
- Existing single-column foreign keys are replaced with composite tenant-aware constraints; existing rows are validated during migration rather than silently repaired.
- Persistent startup now requires migration head `012_tenant_bound_foreign_keys`.
- Added PostgreSQL integration coverage proving direct SQL cannot create a transaction or ledger entry that references another tenant's account.
- Transfer validation now rejects same-account source/destination pairs before any state mutation.
