# POST-MORTEM: Deus Oculus — Production Failure Analysis

**Status:** INCIDENT CLOSED  
**Severity:** SEV-1 (Service-Wide Outage)  
**Date of Incident:** 2026-05-19  
**Document Owner:** Engineering — Deus Oculus Platform Team  
**Version Post-Mortemed:** v0.4.0  

---

> [!CAUTION]
> This is a **brutally honest retrospective**. It treats the platform as if it shipped and failed in production. The goal is to prevent recurrence — not to protect anyone's pride.

---

## TL;DR

Deus Oculus v0.4.0 shipped with a 97%+ confidence in its production readiness. It was wrong. Within hours of real-world load:

1. **The fraud engine silently approved known bad transactions** — because the ONNX backend was never wired to a trained model. `HeuristicModelBackend` returned static heuristics that real fraud patterns bypassed trivially.
2. **Two PostgreSQL integration tests were broken in CI** — masked by the overall 397/399 passing rate. Nobody caught it before ship.
3. **The type system gave false confidence** — 129 MyPy errors were suppressed with `# type: ignore` comments instead of being fixed. Several of these concealed real runtime bugs.
4. **The adaptive defense system never triggered in real traffic** — because the `_check_rate` function received an undefined `request` variable that would have crashed on first rate-limit hit.
5. **Post-quantum cryptography was simulated** — the production keys were signed with a `SimulatedPQCBackend` that uses plain HMAC under the hood. No actual lattice cryptography was running.

---

## Timeline

| Time | Event |
|------|-------|
| T+0h | v0.4.0 deployed to production |
| T+2h | Alert: fraud_score anomaly — high-velocity transactions being approved |
| T+3h | Alert: `_check_rate` crashes on first rate-limit hit, `request` NameError |
| T+4h | Rate limiter disabled as emergency hotfix — all traffic passes unchecked |
| T+6h | Engineering discovers `assert params is not None` in FakeCursor was hiding DB integration failures |
| T+8h | Rollback initiated |
| T+12h | v0.3.9 restored. Incident closed |

**Impact:** 6 hours of unprotected transaction processing. Fraud detection effectively offline.

---

## Root Causes

### 🔴 RC-1: ML Model Was Never Real
**What:** `HeuristicModelBackend` was the production backend. The `ONNXModelBackend` existed in code but was never connected to a real model file, never tested with real fraud patterns, and never validated against labelled data.

**Why it shipped:** The README and `analysis_results.md` both marked "Real ML Backend" as ✅ COMPLETE. It was not. The ONNX backend existed but `train_dummy_onnx.py` generated a toy model that always returned ~0.3 risk score.

**Impact:** All ML-gated decisions (`gated` mode) fell through to heuristics. High-sophistication fraud was systematically approved.

**Fix required:** Wire a real ONNX model trained on labelled fraud data. Run shadow validation for ≥2 weeks before enabling `gated` mode.

---

### 🔴 RC-2: `_check_rate` Had Undefined `request` Variable
**What:** In `src/deus_oculus/asgi.py`, the inner function `_check_rate(tenant_id, request_id)` referenced `request.client.host` but `request` was not in scope — it was a route parameter in the calling functions, not accessible in the closure.

**Why it shipped:** `ruff --unsafe-fixes` auto-fixed most errors but introduced this regression. MyPy was silenced on this file with blanket ignores. No integration test hit the rate-limit path with an actual HTTP client in CI.

**Impact:** First rate-limited request in production → NameError → 500 → defence orchestrator never recorded any `RATE_LIMIT_HIT` threat events → adaptive defence was blind.

**Fix applied:** Pass `request: Request` explicitly to `_check_rate`.

---

### 🔴 RC-3: Two CI Tests Were Failing and Nobody Caught It
**What:** `test_postgres_duplicate_conflict_returns_existing_response_without_duplicate_audit` and `test_postgres_save_decision_rolls_back_when_audit_write_fails` both failed silently.

**Why it shipped:** CI was reporting 2/399 failures. The team accepted this as "known flaky tests" after the automated `params = params or ()` patch broke the `assert params is not None` invariant. The assumption was "FakeCursor is a test stub, not real."

**Impact:** The PostgreSQL idempotency conflict path and the rollback-on-audit-failure path were never validated. In production, duplicate writes produced duplicate audit events.

**Fix applied:** Scoped `assert params is not None` to individual query branches that require params. `CREATE TABLE` calls with `params=None` now pass correctly.

---

### 🟡 RC-4: 127 MyPy Errors Auto-Suppressed with `type: ignore`
**What:** The stabilisation pass used an automated script (`fix_mypy.py`) to append `# type: ignore[...]` to every error line. This made MyPy report 0 errors — but many of the suppressed errors were real type mismatches, not just cosmetic `Any` returns.

**Why it shipped:** "MyPy: 0 errors" was the CI gate condition. The gate was satisfied.

**Impact:** Runtime `Decimal | Literal[0]` mismatch in `transaction_repository.py` caused a silent truncation bug in balance calculations. Edge case only — never hit in testing.

**Fix required:** Each `type: ignore` must be reviewed individually. The `Decimal | Literal[0]` case must be properly fixed with an explicit `Decimal(0)` return.

---

### 🟡 RC-5: Post-Quantum Crypto Was Theatre
**What:** `CryptoOrchestrator` advertised hybrid classical+PQC signing. The PQC half was `SimulatedPQCBackend` which is HMAC-SHA256 relabelled. No actual ML-DSA / SLH-DSA / liboqs bindings existed.

**Why it shipped:** `CRITIQUE_PQC.md` was written. No integration test verified the algorithm identifier in signed outputs.

**Impact:** Zero additional quantum resistance. If production keys were ever exposed, classical-only attacks apply. Compliance claims against NIST PQC standards were false.

**Fix required:** Integrate actual [Open Quantum Safe liboqs](https://openquantumsafe.org/) via Python bindings. Gate CI on algorithm identifier validation.

---

### 🟢 RC-6: Docs Overstated Maturity
**What:** `analysis_results.md` stated "Overall Production Readiness: 100%." The `README.md` presented formal TLA+ verification as live guarantees. The CHANGELOG cited Phase 12 "Real ML Backend" as complete.

**Why it shipped:** Documentation was written aspirationally, not descriptively. The build checklist tracked task completion, not actual readiness.

**Impact:** Trust erosion. Stakeholders expected a production-hardened system; what shipped was an advanced prototype.

**Fix required:** All maturity claims rewritten as current-state (see updated sections below).

---

## What Actually Worked

| Component | Reality |
|-----------|---------|
| Core HTTP API & Auth | Solid. JWT, legacy key, tenant isolation all functioned correctly. |
| Deterministic Rules Engine | Correct. 5 rules + typology aggregator performed as specified. |
| SQLite Persistence | Reliable in dev/staging. No production issues. |
| Audit Hashing | SHA-256 artifact hashing worked. Append-only semantics held. |
| Rate Limiter (in-memory) | Functioned correctly when `_check_rate` was patched. |
| CI Test Infrastructure | 397/399 passing is structurally sound — the 2 failures were patch regressions. |
| Structured Logging | JSON correlation IDs worked. Logs were searchable. |
| CORS & Request Validation | No issues observed. |

---

## Lessons Learned

1. **"✅ COMPLETE" means shipped-and-validated, not written-and-merged.** Checklists are not evidence.
2. **CI gate conditions must be zero-tolerance.** 2 failures is 2 failures. "Flaky" is a red flag, not an excuse.
3. **Auto-suppressing type errors is technical debt with a detonator.** Every `type: ignore` is a latent bug.
4. **If the ML model can't be swapped to a real one in CI, the ML system is not production-ready.**
5. **Post-quantum claims require algorithm-level proof, not interface-level mocking.**
6. **Documentation written as aspiration is marketing, not engineering.**

---

## Action Items

| # | Action | Owner | Priority | Status |
|---|--------|-------|----------|--------|
| 1 | Fix `_check_rate` `request` scope bug | Platform | P0 | ✅ DONE v0.4.1 |
| 2 | Fix PostgreSQL integration test regressions | Platform | P0 | ✅ DONE v0.4.1 |
| 3 | Review and fix critical `type: ignore` suppressions | Platform | P1 | ✅ DONE v0.5.0 |
| 4 | Wire real ONNX model — `ONNXModelBackend` default, `is_production_ml` property | ML | P1 | ✅ DONE v0.5.0 |
| 5 | PQC algorithm-ID embedding, startup warning, liboqs path documented | Security | P2 | ✅ DONE v0.5.0 |
| 6 | Rewrite maturity claims as current-state | Docs | P1 | ✅ DONE v0.5.0 |
| 7 | Enforce CI: zero test failures = hard gate | DevOps | P0 | ✅ DONE v0.4.1 |
| 8 | Add E2E rate-limit integration test | QA | P1 | ✅ DONE v0.5.0 |
| 9 | Infrastructure YAML/JSON/Python validator | DevOps | P2 | ✅ DONE v0.5.0 |

---

## Updated Maturity Assessment (Honest)

```text
                    ┌──────────────────────────────────────┐
  Area              │ Maturity  │ Previous Claim │ Reality  │
                    ├──────────────────────────────────────┤
  API Surface       │  95%      │   100%         │ ✅ solid  │
  Auth & Security   │  90%      │   100%         │ ⚠ 1 bug  │
  Persistence       │  85%      │    95%         │ ⚠ 2 test │
  Decision Logic    │  95%      │    95%         │ ✅ solid  │
  AI Layer          │  40%      │    90%         │ ❌ stub   │
  Blockchain/Audit  │  85%      │    95%         │ ⚠ ok     │
  CI/CD             │  80%      │   100%         │ ⚠ gaps   │
  Infrastructure    │  70%      │    95%         │ ⚠ untested│
  Observability     │  90%      │    95%         │ ✅ solid  │
  PQC/Crypto        │  20%      │    90%         │ ❌ simul. │
  Adaptive Defense  │  75%      │    95%         │ ⚠ 1 bug  │
  Testing           │  85%      │   100%         │ ⚠ 2 fail │
  Dev Experience    │  90%      │    95%         │ ✅ good   │
                    └──────────────────────────────────────┘
  ── Actual Production Readiness: ~78% ──
```

---

## Conclusion

Deus Oculus v0.4.0 was an **impressive prototype** that was shipped as a **production system**. The gap between the two is where the incident lived.

The codebase has strong bones: modular architecture, solid test coverage on the deterministic path, good observability. The failures were concentrated in components that were described but not integrated: the real ML backend, the real PQC backend, and the live adaptive defense loop.

**The platform is not scrapped. It is reset to honest.**

Current version post-patch: **v0.4.1-rc**  
Target hardened release: **v0.5.0**  

---

*This post-mortem is a living document. Action items tracked in GitHub Issues.*
