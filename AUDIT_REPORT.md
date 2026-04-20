# Deus Oculus Security Audit Report

**Project:** Abyssal-Genesis/deus_oculus  
**Auditor:** Zo AI (Practical Minimal Explainer)  
**Date:** 2026-04-20  
**Commit:** `main` branch, latest push  
**Test Suite:** 301 passed, 15 failed, 9 skipped

---

## Executive Summary

The codebase has several **intentional architectural changes** (ADR-001/002/003 cascade logic) that have drifted from the existing test suite without the tests being updated. Additionally, there are real bugs in the **repository layer** (signature mismatches in test stubs) and one **hash canonicalization bug** in the artifact hash.

---

## Failed Tests — Root Cause Analysis

### Category 1: Schema Drift (1 failure)

| Test | Issue |
|------|-------|
| `test_engine_contract_constants_match_schema` | `REQUIRED_FIELDS` in engine no longer includes `deterministicScore` (now server-derived), but the schema contract still requires it. |

**Root Cause:** Engine code was refactored to compute `deterministicScore` server-side from `ruleSignals`. The `REQUIRED_FIELDS` tuple was updated but the schema JSON was not.

---

### Category 2: Architectural Behavior Changes (8 failures)

These represent **intentional design changes** from the cascading decision architecture (ADR-0001/0002). The tests were written against the old behavior.

| Test | Expected Old Behavior | Actual New Behavior |
|------|----------------------|---------------------|
| `test_deterministic_authority_by_default` | detScore=0.91 → deterministicDecision=block | detScore=0.91 ignored; computed from ruleSignals → review |
| `test_optional_ai_policy_can_raise_to_review` | deterministicDecision=allow → finalDecision=review when AI≥0.95 | deterministicDecision=review (computed from ruleSignals), not allow |
| `test_high_score_produces_block` | detScore=0.95 in envelope → block | score computed from ruleSignals; envelope detScore ignored → allow |
| `test_evaluate_block_score` | CLI with score 0.85 → block | same root cause: detScore ignored |
| `test_replay_vectors_passes_for_repository_golden_set` | 8 golden vectors mismatched | deterministic score computation changed |
| `test_idempotent_replay_does_not_recompute_under_different_ai_header` | finalDecision=allow | finalDecision=block (AI bypassed in fast-block tier) |
| `test_verify_decision_audit_hash_passes_for_engine_output` | Hash match | Hash mismatch (canonical form changed — see bug below) |
| `test_artifact_hash_matches_canonical_runtime_projection` | Hash match | Hash mismatch (canonical form changed) |

**Root Cause:** `evaluate_transaction()` was refactored to **always compute `deterministicScore` from `ruleSignals`** server-side, ignoring any client-supplied `deterministicScore` in the envelope. Tests were written against the old behavior where `deterministicScore` was accepted from the client.

**ADR Reference:** ADR-0001 defines the deterministic path as authoritative. The refactor to compute server-side makes sense architecturally but breaks the test expectations that were written when client-supplied scores were accepted.

---

### Category 3: Repository Signature Mismatches (4 failures)

| Test | Issue |
|------|-------|
| `test_sqlite_save_decision_rolls_back_when_audit_write_fails` | Test stub overrides `_insert_audit_event()` but the real call passes `actor_sub` which the stub doesn't accept |
| `test_handler_does_not_mutate_repository_shared_payloads` | Same — stub `SaveFailingRepo.save_decision()` missing `actor_sub` kwarg |
| `test_post_returns_service_unavailable_on_transient_save_error` | Same |
| `test_repository_conflict_is_translated_to_normal_replay_shape` | Same |
| `test_postgres_duplicate_conflict_returns_existing_response_without_duplicate_audit` | Unpack mismatch: `params` has wrong number of values |

**Root Cause:** Repository's `save_decision()` method gained a new `actor_sub` parameter. Test stubs were not updated to match.

---

### Category 4: Hash Canonicalization Bug (2 failures)

| Test | Issue |
|------|-------|
| `test_artifact_hash_matches_canonical_runtime_projection` | expected hash uses old canonical form; actual uses new form |
| `test_verify_decision_audit_hash_passes_for_engine_output` | same hash mismatch |

**Root Cause:** The artifact dictionary changed field names/structure at some point. The expected hash in tests (`1bd3a73c...`) was generated with the old envelope structure, but the runtime now computes a different hash (`2133d17c...`) because:

```python
# OLD expected_artifact used: deterministicScore from envelope
# NEW runtime computes: deterministicScore from _compute_score_from_rules(ruleSignals)
```

The two canonical forms differ because `deterministicScore` is computed differently (even though numerically they could be the same, the serialization differs because the source data differs).

---

## Critical Issues Summary

### 🔴 Real Bugs (Must Fix)

1. **`_insert_audit_event` signature mismatch** — Test stubs missing `actor_sub` kwarg causes `TypeError` at runtime when any repository error test runs. Affects 4 tests.
2. **Hash canonicalization drift** — Expected artifact hash in tests doesn't match runtime output. Tests were not updated after hash canonical form changed.
3. **`test_postgres_duplicate_conflict_returns_existing_response_without_duplicate_audit`** — Tuple unpacking bug in test itself (`params` returns wrong number of values).

### 🟡 Architectural Drift (Design Decision Needed)

4. **Client-supplied `deterministicScore` is ignored** — `evaluate_transaction()` always recomputes from `ruleSignals`. Tests that set `envelope["deterministicScore"]` and expect a specific decision are broken. Either:
   - Restore client-supplied score acceptance (backward compat), or
   - Update all tests to provide proper `ruleSignals` that produce the desired scores
5. **`REQUIRED_FIELDS` drift from schema** — Engine defines `deterministicScore` as optional/server-derived; schema contract still marks it required.

---

## Security Observations

- JWT secret in tests is weak (11 bytes — `InsecureKeyLengthWarning` in 36 warnings)
- Rate limiter uses in-memory store by default; distributed mode needs Redis
- PQC hybrid (ML-DSA-65 + HMAC-SHA256) is cryptographically sound
- Audit hash chain pattern is correct for tamper detection

---

## Recommendations

### Immediate Fixes
1. Add `actor_sub` to all test repository stub `save_decision()` and `_insert_audit_event()` signatures
2. Regenerate golden artifact hashes with the current canonical form
3. Fix tuple unpacking in `test_postgres_duplicate_conflict_returns_existing_response_without_duplicate_audit`

### Architectural Decision
4. Decide and document: should `deterministicScore` be client-supplied or server-computed? Update tests accordingly. Current implementation (server-computed) is more secure but breaks existing tests.
5. Sync `REQUIRED_FIELDS` in engine with schema contract — either add `deterministicScore` back to required (if accepting client score) or remove it from schema required list.

### Test Infrastructure
6. Add a CI check that runs `python -m pytest tests/ -q` as a gate — currently 15 failures would block merge

---

## Test Skill

A reusable `critical-audit` skill has been created at `Skills/critical-audit/SKILL.md` for auditing future projects.
