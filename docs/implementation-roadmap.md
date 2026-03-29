# Implementation Roadmap

## Milestone Status Tracker

| Milestone | Status | Current evidence | Next concrete action |
| --- | --- | --- | --- |
| M1 Deterministic Core Bring-up | In progress | API, engine, and deterministic tests are present under `src/deus_oculus/` and `tests/`. | Complete rule-pack expansion and document reproducibility baseline against golden test vectors. |
| M2 Operability | In progress | Health/readiness/metrics endpoints and initial load harness are implemented. | Add CI perf budget gate execution using real load output from a started API instance. |
| M3 AI Shadow Mode | Planned | Architecture scaffolding and docs exist; no shadow deployment workflow yet. | Add feature pipeline and shadow comparison reports. |
| M4 Blockchain Integrity Rail | Planned | Artifact hashing and docs foundations exist. | Integrate smart-contract gateway and verification runbook automation. |
| M5 Controlled Policy Integration | Planned | Governance intent captured in roadmap/docs. | Add approval workflow and bounded policy influence controls in code. |

## Milestone 1 — Deterministic Core Bring-up
- [x] Define transaction ingress contract.
- [ ] Implement baseline rule packs and typology mapping.
- [ ] Validate deterministic decision reproducibility with golden vectors.

## Milestone 2 — Operability
- [x] Add metrics/traces/log correlation IDs.
- [ ] Establish SLO dashboards and paging policy.
- [ ] Run load tests for latency and TPS targets with enforceable CI budgets.

## Milestone 3 — AI Shadow Mode
- [ ] Stand up feature pipeline and model server.
- [ ] Run shadow scoring with no customer impact.
- [ ] Compare model lift vs deterministic-only baseline.

## Milestone 4 — Blockchain Integrity Rail
- [x] Canonicalize decision artifacts and hashing.
- [ ] Integrate smart contract gateway.
- [ ] Deliver auditor verification runbook.

## Milestone 5 — Controlled Policy Integration
- [ ] Define model-risk governance and approvals.
- [ ] Enable bounded policy influence where approved.
- [ ] Expand cross-institution intelligence sharing.

## Snapshot: What is done, what is left, and what to improve next

### Stabilization phase (current execution order)

| Phase | Focus | Status | Notes |
| --- | --- | --- | --- |
| 1 | Contract unification | Complete | Canonical request contract + runtime/OpenAPI alignment checks are now enforced. |
| 2 | Auth hardening | Complete | Legacy API-key authorization is tenant/scope constrained with endpoint restrictions. |
| 3 | Concurrency correctness | Complete | Shared in-memory limiter/metrics paths are synchronized for threaded request handling. |
| 4 | Idempotent persistence race handling | In progress | Repository conflict paths are implemented; continue backend soak tests under heavy contention. |
| 5 | CI/validation guardrails | In progress | Drift checks exist in `scripts/validate_repo.py`; continue tightening perf and failure-mode gates. |

### What is done
| Area | Completed baseline |
| --- | --- |
| Deterministic core | API and engine scaffolding with deterministic test coverage. |
| Operability | Health/readiness/metrics endpoints and initial load-test harness. |
| Integrity rail | Canonical decision artifact hashing foundation for auditability. |

### What is left
| Milestone | Remaining work |
| --- | --- |
| M1 Deterministic Core Bring-up | Expand baseline rule packs and typology mapping; validate reproducibility with golden vectors. |
| M2 Operability | Add SLO dashboards and paging policy; enforce CI perf budgets from API-backed load test results. |
| M3 AI Shadow Mode | Implement feature pipeline/model server; run shadow scoring and measure lift vs deterministic baseline. |
| M4 Blockchain Integrity Rail | Integrate smart-contract gateway and publish auditor verification runbook. |
| M5 Controlled Policy Integration | Implement governance approvals and bounded policy influence controls. |

### Immediate improvements (next 2-3 sprints)
| Priority improvement | Primary owner | Target sprint | Success criteria |
| --- | --- | --- | --- |
| Determinism gate in CI: add versioned golden vectors and deterministic replay checks on every PR. | Platform Engineering | Sprint 1 | CI fails on any non-deterministic replay mismatch and publishes diff artifacts for triage. |
| Perf gate in CI: wire `scripts/load_test.py` and `scripts/check_perf_budget.py` with fail-fast thresholds. | SRE + Backend | Sprint 1 | Pull requests are blocked when p95 latency or TPS budget falls outside defined limits. |
| Auditability automation: add a smoke test that validates checksum/proof verification flow used by auditors. | Security + Compliance Engineering | Sprint 2 | One-command verification passes in CI and outputs auditor-readable proof artifacts. |
| Milestone execution ownership: assign DRI, delivery date, and measurable KPI for each M1-M5 action item. | Program Management + Tech Leads | Sprint 2 | Each milestone task has an accountable owner, due date, and KPI tracked in weekly review. |

### Phase 4 & 5 fast-follow improvements (requested acceleration)

| Priority | Improvement | Why now | Exit criteria |
| --- | --- | --- | --- |
| P0 | Add deterministic race harness for duplicate `(tenant_id, transaction_id)` writes across SQLite and PostgreSQL jobs. | Converts phase-4 behavior from unit confidence to production-like evidence. | Repeated high-contention runs show zero 500s and deterministic idempotent replay outcomes. |
| P0 | Add CI gate that fails when repository conflict handling regresses (single + batch endpoints). | Prevents accidental regression in idempotency semantics while API evolves. | PR fails if replay-on-conflict or conflict error mapping changes unexpectedly. |
| P1 | Publish perf-budget and transient-failure dashboards for the validation suite. | Makes phase-5 guardrail health visible and actionable for reviewers. | Weekly report tracks pass rate, p95 duration, and flaky-test counts with owners assigned. |
| P1 | Add runbook for troubleshooting idempotency and contract-drift failures in CI. | Speeds triage and keeps iteration fast as requested. | One-page runbook linked from CI artifacts with copy/paste recovery commands. |
