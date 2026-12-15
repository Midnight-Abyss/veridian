# Veridian — Banking and Fraud Decisioning Prototype

## Architecture Overview

Veridian is an experimental banking and fraud-decisioning prototype. It combines domain models, Go and Python application surfaces, SQLAlchemy repositories, fraud controls and audit/reconciliation components. Its formal specifications and tests cover selected invariants; they do not certify the complete system as production-ready. Use the upgrade roadmap and release gates before any real financial use.

### Formal Verification (TLA+)

Three TLA+ specifications formally verify core banking invariants:

| Spec | Invariants Verified |
|------|-------------------|
| `tla+/BankingSystem.tla` | Double-entry, no money creation, frozen account isolation, idempotency, balance non-negativity, transaction atomicity |
| `tla+/FraudDetection.tla` | Score bounds [0,1], all transactions scored, blocked transactions invariant, audit trail append-only, reversal preserves original |
| `tla+/Reconciliation.tla` | Global balance, per-account balance, hash chain integrity, no orphaned entries, double-entry per transaction |

### Go Banking Application

```
cmd/
  bank/              — Banking REST API server
  veridian/       — Fraud intelligence CLI
internal/
  banking/
    domain/          — Account, Transaction models with invariants
    ledger/          — Double-entry ledger with SHA-256 hash chain
    service/         — Account & transaction processing
    api/             — REST API with auth, CORS, rate limiting
    fraud/           — Fraud evaluation engine
    compliance/      — AML/CTR/SAR alerting
    repository/      — PostgreSQL repository adapter (not yet wired into the Go server)
  config/            — Configuration management
```

### Python banking persistence

The Python SQLAlchemy repository layer supports tenant-aware customer, account, transaction and ledger records. Alembic migration `003_tenant_scoped_banking` assigns existing rows to the isolated `legacy` tenant and changes transaction idempotency uniqueness to `(tenant_id, idempotency_key)`. Migration `004_audit_actor_subject` adds the authenticated subject to persisted audit events. Tenant-scoped repository methods are available for reads and updates; cross-tenant account/transaction/ledger associations are rejected by repository validation.

`PersistentBankingService` now provides a database-backed transfer path that locks accounts in deterministic order and commits both balance updates, the completed transaction and both ledger entries in one Unit of Work. It also scopes idempotency by tenant and rolls back the full operation on persistence failure. The existing Python and Go HTTP entrypoints are not yet wired to this adapter; the Go HTTP server still constructs in-memory services. A green test suite or successful migration does not make this prototype suitable for processing real funds.

### Banking API security boundary
A separate opt-in adapter, `src/veridian/banking/api/persistent_routes.py`, now provides JWT-scope- and tenant-claim-protected account reads and durable transfers through `PersistentBankingService`. It is intentionally not mounted by the default ASGI app; the legacy router is still unsafe to expose and the remaining banking operations are not yet migrated.


The standalone FastAPI banking router in `src/veridian/banking/api/routes.py` is **not mounted** by the decisioning ASGI application. Its current handlers use a mutable process-global service registry and do not enforce JWT authentication, route scopes, or tenant authorization. Do not mount or expose this router until authenticated tenant context is propagated through every handler and all reads and writes use tenant-scoped durable services. The separate `veridian-server` banking demo also remains an in-memory application and must not be treated as durable financial infrastructure.

### Standards mapping (not a compliance attestation)

The following table records design areas mapped to standards terminology. It is not evidence of certification, a completed control assessment, or compliance with the listed frameworks. Control effectiveness, scope, operating evidence and independent assessment remain unverified.

| Reference framework | Prototype areas mapped |
|----------|---------------|
| ISO 27001 | RBAC, encryption (AES-256-GCM), audit logging, security policies |
| PCI DSS | PAN masking, CVV never stored, card data encryption, key rotation |
| SWIFT CSP | User management, segregation of duties, threat monitoring, incident response |
| ISO 20022 | PACS.008/PAIN.001 XML messaging, validation, parsing |
| NIST CSF | Identify (vulnerability mgmt), Protect (encryption/RBAC), Detect (monitoring), Respond (incidents), Recover (reconciliation) |

## Quick Start

### Prerequisites
- Go 1.22+
- PostgreSQL 16+
- Docker (optional)

### Build & Run

```bash
# Build both binaries
make build

# Run the fraud-decisioning API (not the banking demo)
make run-cli

# Run the explicitly isolated in-memory demo only
docker compose --profile legacy-demo up --build bank-demo

# Persistent banking is a separate, PostgreSQL-only entrypoint.
# Configure VERIDIAN_BANKING_DATABASE_URL, VERIDIAN_DB_URL,
# VERIDIAN_JWT_SECRET and VERIDIAN_ALLOWED_TENANTS before proceeding.
# Apply reviewed Alembic migrations, then start:
alembic upgrade head
veridian-persistent-bank
```

### CLI Usage

```bash
# Evaluate transaction
veridian evaluate --score 0.85 --amount 50000

# Sign audit payload
veridian sign --data "audit payload" --mode hybrid

# Check security posture
veridian posture

# Simulate threat
veridian threat --type auth_brute_force --count 15

# Check API health
veridian health --url http://localhost:8080
```

### API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/v1/banking/accounts` | Create account |
| GET | `/v1/banking/accounts/{id}` | Get account |
| GET | `/v1/banking/accounts/{id}/balance` | Get balance |
| POST | `/v1/banking/accounts/{id}/freeze` | Freeze account |
| POST | `/v1/banking/accounts/{id}/unfreeze` | Unfreeze account |
| POST | `/v1/banking/accounts/{id}/close` | Close account |
| POST | `/v1/banking/transfers` | Transfer funds |
| POST | `/v1/banking/deposits` | Deposit funds |
| POST | `/v1/banking/withdrawals` | Withdraw funds |
| GET | `/v1/banking/transactions/{id}` | Get transaction |
| GET | `/v1/banking/health` | Health check |

## Security Invariants (TLA+ Verified)

1. **Double-Entry**: `∀ tx: sum(debits) = sum(credits)`
2. **No Money Creation**: `∀ acct: balance + overdraft >= 0`
3. **Frozen Isolation**: `frozen acct → no operations`
4. **Idempotency**: `same key → same result`
5. **Score Bounds**: `∀ tx: 0.0 ≤ fraudScore ≤ 1.0`
6. **Audit Append-Only**: `∀ i < j: audit[i].clock ≤ audit[j].clock`
7. **Hash Chain**: `∀ entry: hash = SHA-256(prev + tx + acct + amount)`

## Tests

```bash
# Python tests (existing)
python -m pytest tests/ -q

# Go tests
go test ./internal/... -v -cover
```


## Go API security configuration

The Go banking API now requires a signed HS256 JWT with a valid `exp`, `iss`, `aud`, subject, scope and tenant claim. A raw bearer copy of the signing secret is not accepted. The issuer and audience defaults align with the Python service (`veridian` and `veridian-api`). Read routes require `bank:read`; state-changing routes require `bank:write` (or an administrative scope). Account ownership is derived from the signed token's tenant and subject; a client-supplied `customer_id` is ignored. Account and transaction reads and mutations are checked against that owner key to prevent cross-subject and cross-tenant IDOR.

Before production deployment:
- Set a unique `BANK_JWT_SECRET` of at least 32 bytes (or provide the shared `VERIDIAN_JWT_SECRET`).
- Set `BANK_ENV=production`.
- Use a database URL with `sslmode=verify-full` and a trusted CA bundle; CA-chain and hostname validation are mandatory.
- Configure TLS certificate/key files, or explicitly use a trusted TLS-terminating proxy.
- Set exact browser origins in `BANK_ALLOWED_ORIGINS`; wildcard CORS is disabled.
- Tune `BANK_RATE_LIMIT` for the deployment and place the API behind network-level abuse controls.

The in-process rate limiter is a per-instance safeguard, not a replacement for a distributed gateway limit. The Go API now performs tenant/subject ownership checks at account and transaction resource boundaries. However, its current server wiring remains in-memory; the PostgreSQL repository adapter is not connected to those handlers. The Python SQLAlchemy repository layer now has tenant columns and scoped repository operations, but the application services are not yet backed by it. Do not treat either path as durable production banking.


## Engineering roadmap

See [UPGRADE_ROADMAP.md](UPGRADE_ROADMAP.md) for prioritized gaps, implementation order and release gates.


## Persistent banking deployment lifecycle

The opt-in persistent-only ASGI server disposes its database engine on application shutdown. For its customer-facing routes, the signed JWT `sub` claim must identify the customer record (`Customer.id`); account reads and transfer source accounts are checked against that identity inside the authenticated tenant. It remains a separate entrypoint from the default in-memory/demo service. The persistent banking runtime requires PostgreSQL through the psycopg v3 driver; SQLite is limited to isolated tests and local development, not concurrent financial operations. Configure both VERIDIAN_BANKING_DATABASE_URL (runtime) and VERIDIAN_DB_URL (Alembic), apply reviewed migrations, and verify the exact schema head before startup. Database migration, secret provisioning, TLS/reverse-proxy policy, tenant onboarding, backup/restore, monitoring, and end-to-end operational validation remain deployment responsibilities; this prototype is not approved for production financial processing.

### PostgreSQL tenant row-level security

The persistent banking schema now requires migration `006_banking_tenant_rls`. PostgreSQL enforces `USING` and `WITH CHECK` policies on customers, accounts, transactions and ledger entries using the transaction-local `veridian.tenant_id` setting. `PersistentBankingService` establishes that setting through `UnitOfWork.begin(tenant_id=...)`; PostgreSQL transactions without a tenant context are denied access by the policies. Run the runtime with a dedicated database role that is **not** `SUPERUSER` and does **not** have `BYPASSRLS`; startup now checks these PostgreSQL role flags and refuses a bypass-capable login. The migration/owner role must not be reused as the application login. CI validates the policies with a separate restricted role and proves that a superuser runtime login is rejected. The tenant RLS boundary covers seven tables: customers, accounts, transactions, ledger_entries, disputes, audit_logs and audit_events. The four core banking tables plus both audit tables use the transaction-local tenant setting directly; disputes derive tenant visibility from both their referenced customer and transaction. The persistent API currently exposes only a limited account-read and transfer surface, so RLS coverage must not be mistaken for complete API or operational readiness.
