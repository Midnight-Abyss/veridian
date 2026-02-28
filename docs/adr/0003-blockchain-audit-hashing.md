# ADR-0003: Blockchain for Integrity Proofs, Not Raw Data

- **Status**: Accepted
- **Date**: 2026-02-27

## Decision
Only cryptographic hashes and minimal metadata of decision artifacts are written on-chain. Full decision payloads stay off-chain in encrypted storage.

## Rationale
- Aligns with privacy/data-sovereignty requirements.
- Preserves ledger efficiency and cost control.
- Enables independent audit verification.

## Consequences
- Need canonical artifact serialization before hashing.
- Need verifier tooling for auditors/regulators.

