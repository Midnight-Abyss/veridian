# Production Readiness Assessment

**Status: NOT TIER 4 QUALIFIED — BANKING CORE**  
**Assessment scope:** public repository, default branch `main`.

## What is established
- Python and Go banking paths have debit-limit and numeric-boundary checks, tenant-bound foreign keys, double-entry balance checks, ledger-chain integrity checks and regression coverage for rollback/concurrency.
- PostgreSQL integration tests exercise tenant isolation and the restricted runtime role.
- In-memory event delivery now rejects queue saturation explicitly, drains accepted events on close, and returns defensive history copies.
- Current branch head: `a2760c7e19138e589c9afff7ffc0f7127a92f7e1`.

## Remaining Tier 4 gates
1. Make the persistent transactional service the authoritative application path; the default service still uses in-memory state.
2. Implement a durable transactional outbox, bounded worker lifecycle, idempotent delivery, retry/dead-letter operations and safe webhook destination policy.
3. Complete persistent reversal support, scheduled withdrawal-limit resets and operational recovery semantics.
4. Complete the general-ledger model, including external clearing, fee revenue, interest expense and trial-balance reconciliation.
5. Add deployment/rollback, backup/restore, key rotation, production observability, incident response and independent security review.

## Release boundary
A green CI run and internally balanced ledger chains do not establish a complete bank ledger or operational banking readiness. Reconciliation coverage, durable delivery and production service-path integration remain release gates.
