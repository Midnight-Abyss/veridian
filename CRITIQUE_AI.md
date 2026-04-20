# CRITIQUE: AI Advisory & Fraud Detection Layer
**Reviewer:** Marcus Rodriguez — Principal ML Engineer, $2B+ daily transaction systems
**Date:** 2026-04-20

---

## Executive Verdict

| Area | Status | Rating |
|------|--------|--------|
| AI Model | Heuristic only (NO trained model) | 2/10 |
| Guardrails | Well-structured, production-ready | 8/10 |
| Feature Extraction | Solid foundation | 7/10 |
| ONNX Backend | Stub (not implemented) | 0/10 |

**The AI layer is a prototype masquerading as production. This is acceptable only if a trained model is loaded via ONNX in production.**

---

## Critical Issues

### 🔴 CRITICAL-1: `HeuristicModelBackend` is NOT a Machine Learning Model

```python
# Current "AI" — just weighted formula
score  = deterministic_score * 0.40
score += max_typology_score * 0.25
score += triggered_ratio * 0.20
score += avg_typology_score * 0.15
```

**Problems:**
- No training data, no gradient descent, no loss function
- Weights are arbitrary — why 0.40 not 0.35?
- No calibration (outputs not probability-aligned)
- No explainability beyond simple rules
- Adversaries know exact formula → can craft transactions to game scores

**Fix:** Replace with trained ONNX model before production use.

### 🟡 MEDIUM-2: No model drift detection

Once a model is deployed, there's no monitoring for:
- Score distribution shift (mean risk score drifting over time)
- Feature importance changes
- Accuracy degradation on recent decisions

**Fix:** Add drift detection in `AIAdvisoryService.score()`:
```python
def score(self, envelope):
    output = self._score_internal(envelope)
    self._record_metrics(output.risk_score)  # for drift detection
    return output
```

### 🟡 MEDIUM-3: ONNX backend exists but is never used

The `ONNXModelBackend` class is implemented but `AIAdvisoryService` defaults to `HeuristicModelBackend`. If the intent is to eventually use ONNX, there should be a config flag and a startup check that fails fast if the model file is missing.

**Fix:** Add config check at startup.

### 🟢 LOW-4: Guardrails are strong (praise)

The guardrails implementation is solid:
- Prompt injection patterns cover common attacks
- PII detection is regex-based but comprehensive  
- Blanket score detection (exact 0.0 or 1.0) catches model failure modes
- Fail-safe: guardrail failure never crashes deterministic path

---

## Recommendations

1. **Before production:** Train and deploy a real fraud model (XGBoost/LightGBM → ONNX)
2. **Add model drift monitoring:** Track rolling distribution of `risk_score`
3. **Fail-fast startup:** Assert that ONNX model file exists if mode is not `offline`
4. **Adversarial testing:** Red-team the heuristic weights — an attacker who knows them can minimize `triggered_ratio` and `max_typology_score` to get any score they want
