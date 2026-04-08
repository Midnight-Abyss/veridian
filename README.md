# deus_oculus

Deus Oculus is a fraud-intelligence platform built with **Tazama-compatible real-time decisioning** at its core, featuring a pluggable rule engine, advisory AI boundary, and blockchain audit integrity hashing.

## What this repository contains

- **Modular decision engine** with pluggable rule processors and typology aggregation
- **Production HTTP API** with JWT auth, rate limiting, metrics, and batch processing
- **Dual database backends** — SQLite (default) + PostgreSQL
- Architecture specification, ADRs, and system documentation
- Deployment skeletons for Kubernetes and Terraform
- Comprehensive test suite with golden vector replay
- CI pipelines with linting, type checking, and coverage gates

## Quick Start

```bash
# Install in development mode
python -m pip install -e ".[dev]"

# Run all CI checks
make ci

# Start the server
python -m deus_oculus.api \
  --host 127.0.0.1 \
  --port 8080 \
  --db-path ./data/deus_oculus.db \
  --jwt-secret your-secret-here
```

## Project Structure

```text
src/deus_oculus/
├── api.py               HTTP handler layer
├── auth.py              JWT + legacy API key authentication
├── config.py            Service configuration & CLI parsing
├── engine.py            Deterministic + advisory decision engine
├── middleware.py         Rate limiting, metrics, response helpers
├── repositories.py      SQLite + PostgreSQL persistence
├── rules.py             Rule processor framework & fraud detection
├── cli.py               CLI for local decision evaluation
└── architecture/        Target architecture scaffolding

contracts/               JSON schema contracts
docs/                    Architecture docs, ADRs, API spec
deploy/                  Kubernetes and Terraform skeletons
tests/                   Test suite with golden vectors
scripts/                 Validation, load testing, JWT generation
```

## Rule Engine

The decision engine includes a pluggable rule processor framework with 5 built-in fraud detection rules:

| Rule | Description |
|------|-------------|
| `VelocityRule` | Detects high transaction velocity patterns |
| `AmountThresholdRule` | Flags transactions with anomalous amounts |
| `GeographicAnomalyRule` | Detects geographic inconsistencies |
| `TimePatternRule` | Identifies unusual temporal patterns |
| `IdentityMismatchRule` | Checks for identity-related inconsistencies |

Rules are aggregated into **typologies** (velocity, amount-anomaly, geographic, identity) and blended with the deterministic score for the final decision.

## Core Concept

1. Keep deterministic rules/typologies authoritative for initial releases.
2. Add AI in advisory/shadow mode with reason codes and strict controls.
3. Record integrity proofs to blockchain (hashes/metadata only; no sensitive payloads).
4. Operate cloud-natively with observability and resilience from day one.

## API Endpoints

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `GET` | `/health` | None | Health check |
| `GET` | `/ready` | None | Readiness (DB connectivity) |
| `GET` | `/metrics` | None | Prometheus-style metrics |
| `GET` | `/openapi.json` | None | OpenAPI 3.0 specification |
| `POST` | `/v1/decisions` | JWT | Single decision evaluation |
| `POST` | `/v1/decisions/batch` | JWT | Batch decision evaluation |
| `GET` | `/v1/decisions?transactionId=...` | JWT | Retrieve decision by ID |
| `GET` | `/v1/decisions/recent?limit=...` | JWT | Recent decision summaries |
| `GET` | `/v1/audit/recent?limit=...` | JWT | Recent audit trail events |

## Running Locally

```bash
# Option 1: Direct
python -m pip install -e .
deus-oculus-server \
  --host 127.0.0.1 \
  --port 8080 \
  --db-backend sqlite \
  --db-path ./data/deus_oculus.db \
  --jwt-secret dev-jwt-secret \
  --jwt-issuer deus-oculus \
  --jwt-audience deus-oculus-api \
  --rate-limit-per-minute 120

# Option 2: Docker Compose
docker compose up --build

# Option 3: Platform launchers
./scripts/run-api.sh          # Linux/macOS
scripts\run-api.cmd           # Windows CMD
scripts/run-api.ps1           # Windows PowerShell
```

## JWT Security

Protected endpoints validate HS256 JWT bearer tokens with issuer/audience/expiry checks and scope + tenant authorization. Authentication uses the [PyJWT](https://pyjwt.readthedocs.io/) library.

**Environment variables:**

- `DEUS_OCULUS_JWT_SECRET` — JWT signing secret (**required for production**)
- `DEUS_OCULUS_JWT_ISSUER` (default `deus-oculus`)
- `DEUS_OCULUS_JWT_AUDIENCE` (default `deus-oculus-api`)
- `DEUS_OCULUS_ALLOWED_TENANTS` — comma-separated tenant allowlist
- `DEUS_OCULUS_ALLOWED_SCOPES` — comma-separated scope allowlist
- `DEUS_OCULUS_ALLOW_AUDIT_READ` — permit the `audit:read` scope
- `DEUS_OCULUS_ENABLE_LEGACY_API_KEY` — opt into API key compatibility mode
- `DEUS_OCULUS_API_KEY` — legacy API key value
- `DEUS_OCULUS_MAX_REQUEST_BYTES` — max POST payload size (default `1048576`)
- `DEUS_OCULUS_MAX_BATCH_ITEMS` — max batch item count (default `100`)

> **Warning:** The server logs warnings at startup if JWT secret or API key use insecure defaults.

## Data Backend Selection

- SQLite (default): `--db-backend sqlite --db-path ./data/deus_oculus.db`
- PostgreSQL: `--db-backend postgres --db-url <postgres_dsn>` (requires `pip install deus-oculus[postgres]`)

## Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Lint
make lint

# Type check
make typecheck

# Tests with coverage
make coverage

# Auto-format
make format

# All CI checks
make ci
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for full guidelines.

## Validation

```bash
make validate          # Schema + contract validation
make determinism-gate  # Golden vector replay
make audit-smoke       # Audit artifact verification
make test              # Unit tests
```

## Load Testing

```bash
python scripts/load_test.py \
  --base-url http://127.0.0.1:8080 \
  --token <JWT_TOKEN> \
  --tenant-id bank-a \
  --requests 200 \
  --concurrency 10 > perf-result.json

make perf-gate PERF_RESULT=perf-result.json
```

## Milestone Roadmap

| Milestone | Status |
|-----------|--------|
| M1 Deterministic Core | **In progress** — Rule engine implemented, expanding rule packs |
| M2 Operability | **In progress** — Metrics, health, load testing, CI gates |
| M3 AI Shadow Mode | Planned — Interface boundary defined |
| M4 Blockchain Integrity | Planned — Hashing foundation complete |
| M5 Policy Integration | Planned — Governance framework defined |

See [docs/implementation-roadmap.md](docs/implementation-roadmap.md) for details.

## License

[Apache 2.0](LICENSE)
