# ADR-0002: AI Advisory-first Rollout

- **Status**: Accepted
- **Date**: 2026-02-27

## Decision
AI risk scoring will be deployed in three phases: offline validation, shadow mode, then policy-gated influence.

## Phase Gates
1. **Offline**: backtest against labeled cases and establish precision/recall baselines.
2. **Shadow**: run live inference with zero user impact; capture drift metrics.
3. **Policy-gated**: permit bounded influence only after approval thresholds are met.

## Mandatory Controls
- Reason codes for every model score.
- Drift monitoring and rollback switch.
- Data minimization and PII protection at feature boundaries.

