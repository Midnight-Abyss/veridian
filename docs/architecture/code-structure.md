# Code Structure Scaffold (Preview)

This repository now includes an explicit architecture scaffold package under
`src/deus_oculus/architecture/` to make intended runtime boundaries visible
before full production implementation.

## Modules

- `contracts.py`: shared domain dataclasses (`DecisionEnvelope`, `DecisionResult`)
- `event_director.py`: event dispatch/routing boundary
- `ai_advisory.py`: AI advisory abstraction with score output model
- `audit_gateway.py`: canonical artifact hashing boundary
- `orchestrator.py`: top-level coordinator wiring the boundaries together

## Goal

This is intentionally lightweight and non-invasive. It gives reviewers a concrete
map of the target shape while existing API endpoints continue to use the current
runtime implementation.
