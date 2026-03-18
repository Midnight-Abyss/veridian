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
