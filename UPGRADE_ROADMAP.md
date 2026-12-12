# Veridian Upgrade Roadmap

## Objective
Build a defensible banking/fraud prototype with correct authorization, durable ledger semantics and auditable transaction processing. Do not describe it as production-grade until persistence, controls and compliance evidence are independently validated.

## Priority map (each tier ordered easiest → hardest)

### P0 — Security and financial invariants
1. Enforce signed JWT validation, exact CORS origins and production TLS/database requirements. **Done.**
2. Enforce route-level read/write scopes and tenant-plus-subject account ownership. **Implemented; CI verification pending.**
3. Derive account ownership from signed claims rather than request-body fields. **Done.**
4. Add tests for cross-subject and cross-tenant access, scope separation and raw-secret rejection. **Added; CI verification pending.**
5. Keep account and transaction services out of production use until durable transactional persistence is enabled.

### P1 — Ledger correctness
1. Persist transaction and idempotency records in PostgreSQL with unique constraints.
2. Make ledger entries and account balance updates one database transaction.
3. Add crash-recovery and reconciliation tests for partial failures.
4. Add tenant-aware uniqueness and authorization at repository boundaries.

### P2 — Compliance and operations
1. Add auditable administrative actions and segregation of duties.
2. Add AML/CTR/SAR rule provenance and case-management workflow.
3. Add key rotation, secret-manager integration and structured security events.
4. Add operational SLOs, backup/restore validation and incident response procedures.

### P3 — Advanced intelligence
1. Calibrate fraud scoring against versioned datasets and documented error rates.
2. Add explainable decisions, model drift monitoring and human review.
3. Add standards-compliant external payment rails only after core ledger gates pass.

## Non-linear implementation workflow
Treat authorization and ledger invariants as release gates. While durable persistence is being built, continue independent compliance, testing and observability slices. Never relax account ownership or idempotency checks to unblock integration.

## Exit criteria
Cross-tenant access is denied, all state changes are idempotent and atomic, ledger reconciliation is reproducible, and every privileged action has attributable audit evidence.
