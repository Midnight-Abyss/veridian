# Deus Oculus Target Architecture (Tazama-centric)

## Context
Deus Oculus uses Tazama-compatible deterministic transaction monitoring as the core decision path and layers optional AI and blockchain capabilities around it.

## Design Principles
1. Deterministic rules remain authoritative by default.
2. AI starts in advisory/shadow mode before any enforcement role.
3. Sensitive transactional payloads remain off-chain.
4. All integrations must preserve low-latency decisioning.

## Component View

```mermaid
flowchart LR
  subgraph Core[Tazama Core]
    TX[Transaction API] --> ED[Event Director]
    ED --> RP[Rule Processors]
    RP --> TP[Typology Processor]
    TP --> TD[TAD Processor]
  end

  subgraph AI[AI Layer]
    FEAT[Feature Builder] --> RS[Risk Scorer]
    RS --> EX[Reason Codes]
  end

  subgraph BC[Blockchain Layer]
    AH[Audit Hasher] --> SC[Smart Contract Gateway]
    SC --> LG[Immutable Ledger]
  end

  subgraph OPS[Cloud Ops]
    ES[Event Stream]
    DB[(Operational DB)]
    OM[Observability]
  end

  TX --> ES
  RP --> DB
  TP --> DB
  TD --> FEAT
  EX --> TD
  TD --> AH
  TD --> OM
```

## Runtime Sequence
1. Transaction enters API and is normalized.
2. Event Director dispatches to configured rule graph.
3. Rule outputs are aggregated by typology.
4. TAD processor computes deterministic outcome.
5. AI score is requested and returned with reasons (advisory by default).
6. Final decision + evidence hash emitted to blockchain gateway.
7. Alert/outcome forwarded to case management + analytics.

## SLO Targets
- P95 decision latency: <= 50ms (core deterministic path).
- Availability target: 99.95% per region.
- Audit integrity: 100% decision artifact hash coverage.

