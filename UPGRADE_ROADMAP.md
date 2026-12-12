# Veridian Upgrade Roadmap

## Objective
Build a defensible banking/fraud prototype with correct authorization, durable ledger semantics and auditable transaction processing. Do not describe it as production-grade until persistence, controls and compliance evidence are independently validated.

## Priority map (each tier ordered easiest → hardest)

### P0 — Security and financial invariants
1. Enforce signed JWT validation, exact CORS origins and production TLS/database requirements. **Done.**
2. Enforce route-level read/write scopes and tenant-plus-subject account ownership. **Implemented and verified by CI.**
3. Derive account ownership from signed claims rather than request-body fields. **Done.**
4. Add tests for cross-subject and cross-tenant access, scope separation and raw-secret rejection. **Implemented and verified by CI.**
5. Keep account and transaction services out of production use until durable transactional persistence is enabled.

### P1 — Ledger correctness
1. Add tenant identity to persisted customers, accounts, transactions and ledger entries; scope repository reads/updates and transaction idempotency by tenant. **Implemented; PostgreSQL migration verification is now part of CI. Runtime service wiring remains.**
2. Wire Python banking services and Go banking handlers to the durable repositories with authenticated tenant context. **Not yet implemented.**
3. Make ledger entries and account balance updates one database transaction.
4. Add crash-recovery and reconciliation tests for partial failures.
5. Add database-enforced tenant constraints/RLS and tenant-aware uniqueness at every repository boundary.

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

The tenant-aware SQLAlchemy schema, tenant-scoped repository methods, in-memory transaction tenant propagation and cross-tenant repository/service tests are implemented. The Go banking server and Python API services still use in-memory service state; they are not yet wired to the durable repositories. The new Alembic migration must pass the PostgreSQL CI migration step before this slice is considered complete. No production financial processing is approved by these changes.

## Non-linear implementation workflow
Treat authorization and ledger invariants as release gates. While durable persistence is being built, continue independent compliance, testing and observability slices. Never relax account ownership or idempotency checks to unblock integration.

## Exit criteria
Cross-tenant access is denied, all state changes are idempotent and atomic, ledger reconciliation is reproducible, and every privileged action has attributable audit evidence.
