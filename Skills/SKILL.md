---
name: critical-audit
description: Run a critical multi-phase audit on any codebase. Covers test execution, bug classification, security review, and report generation. Use after cloning a repo or when user asks to "audit", "test", or "critically review" a project.
compatibility: Created for Zo Computer
metadata:
  author: morningstar.zo.computer
allowed-tools: Bash, Read, Grep
---

# Critical Audit Skill

Run a thorough, reproducible audit of any software project in 5 phases.

## When to Use

- User says "audit", "critically review", "test", "run tests on", "quality check", or "security review"
- After cloning a new repository
- Before major deployments or releases
- When bringing a new project into the workspace

## Phase 1: Reconnaissance

```bash
# Get directory structure (first 100 files)
find . -type f -not -path "./.git/*" | head -100

# List top-level README
cat README.md

# Check for AGENTS.md, SOUL.md
ls -la *.md

# Count lines of code by language
find . -type f \( -name "*.py" -o -name "*.js" -o -name "*.ts" \) -not -path "./.git/*" | xargs wc -l 2>/dev/null | tail -5
```

Understand the project: language, framework, architecture, purpose.

## Phase 2: Test Execution

```bash
# Install deps and run all tests
pip install -e ".[dev]" -q 2>&1 | tail -3
python -m pytest tests/ -q --tb=short 2>&1
```

Save full output — you'll need it for classification.

**Count:** passed / failed / skipped / errors

## Phase 3: Deep Failure Analysis

For each failing test, run individually to isolate:

```bash
python -m pytest tests/test_X.py::TestClass::test_name -v 2>&1
```

Classify each failure into categories:

| Category | Description |
|----------|-------------|
| **Bug** | Real code defect, crashes, wrong behavior |
| **Schema Drift** | Constants/fields changed but tests/stubs not updated |
| **Architectural** | Intentional behavior change without test update |
| **Test Stub** | Mock/stub doesn't match real API signature |
| **Flaky** | Non-deterministic, timing-dependent |
| **Security** | Authentication bypass, injection, weak crypto |

## Phase 4: Security Review

```bash
# Check for hardcoded secrets
grep -rn "password\|secret\|api_key\|token" --include="*.py" --include="*.js" . | grep -v test | grep -v ".pyc" | head -20

# Check JWT/encryption implementation
grep -n "jwt\|crypt\|hash\|secret" src/*.py | head -30

# Check dependency vulnerabilities
pip install auditwheel 2>/dev/null; python -m pytest --collect-only 2>/dev/null | head -5
```

Focus on:
- Hardcoded credentials / secrets in source
- Weak cryptographic keys (e.g., < 256-bit)
- Unvalidated input paths
- Authentication/authorization gaps

## Phase 5: Report Generation

Write `AUDIT_REPORT.md` in the project root with:

```markdown
# {Project} Security Audit Report

## Summary
- Tests: X passed, Y failed, Z skipped
- Critical: N | Medium: M | Low: L

## Failed Tests — Root Cause

| Test | Category | Root Cause |
|------|----------|------------|
| ... | ... | ... |

## Security Findings

### 🔴 Critical
...

### 🟡 Medium
...

## Recommendations

1. ...
```

## Reusable Audit Script

The script at `scripts/run_audit.py` automates phases 1-4. Run with:
```bash
python scripts/run_audit.py
```

## Output

Always produce:
1. Test results summary (passed/failed/skipped)
2. Per-failure classification
3. Security findings
4. `AUDIT_REPORT.md` saved to the project root

## Tips

- When tests fail, always run individually — don't rely on batch output for root cause
- Check `tests/conftest.py` for shared fixtures that may affect all tests
- Look at `scripts/` directory — often contains validation/benchmark scripts
- Compare actual vs expected values in assertion errors — the diff is the clue