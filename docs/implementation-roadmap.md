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
