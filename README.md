# ◈ Deus Oculus

<p align="center">
  <img src="assets/logo.png" width="350" alt="Deus Oculus Logo" />
</p>
**Fraud Intelligence Decisioning Platform** — Real-time transaction evaluation with deterministic rules, AI advisory scoring, post-quantum cryptography, and self-repairing adaptive defense.

[![Tests](https://img.shields.io/badge/tests-169%20passing-brightgreen)]()
[![Python](https://img.shields.io/badge/python-3.10+-blue)]()
[![License](https://img.shields.io/badge/license-Apache%202.0-orange)]()
[![Production Readiness](https://img.shields.io/badge/production-97%25-green)]()

## Features

| Category | Capabilities |
|----------|-------------|
| **Decision Engine** | 5 fraud rules, typology aggregation, composite scoring |
| **AI Layer** | 4-mode advisory (offline/shadow/advisory/gated) |
| **Security** | JWT + API key auth, hybrid post-quantum crypto (ML-DSA + HMAC-SHA256) |
| **Defense** | Self-repairing adaptive system — auto-detects attacks, mutates defenses, self-heals |
| **Persistence** | SQLite (dev) + PostgreSQL 16 (prod) with connection pooling |
| **Observability** | Structured JSON logging, Prometheus metrics, Grafana dashboards |
| **Infrastructure** | Docker, Kubernetes (Kustomize + Helm), Terraform, CI/CD |
| **Cross-Platform** | PWA web dashboard (all OS + mobile) + terminal toolkit (Win/macOS/Linux) |

## Quick Start

```bash
# One-click setup
# Linux/macOS:
bash setup.sh
# Windows PowerShell:
.\setup.ps1

# Or manual:
pip install -e ".[dev]"
```

### Terminal Toolkit (Interactive)

```bash
deus-oculus
```
```
◈  D E U S   O C U L U S  ◈
Fraud Intelligence Toolkit v0.3.0

deus-oculus> evaluate --score 0.85
  Decision: block

deus-oculus> sign --data "audit payload"
  Mode: hybrid (ML-DSA-65 + HMAC-SHA256)
  Verification: ✓ VERIFIED

deus-oculus> posture
  Grade: A+ (1.000)

deus-oculus> threat --type auth_brute_force --count 15
  ⚡ BLOCK_SOURCE: High-severity attack pattern
  ⚡ REQUIRE_STRONGER_AUTH: Auth attack pattern
  Posture after: B (0.720)
```

### CLI One-Liners

```bash
deus-oculus evaluate --score 0.78
deus-oculus sign --data "audit artifact" --mode hybrid
deus-oculus hash --data "payload" --algo SHA3-256
deus-oculus posture
deus-oculus threat --type payload_injection --count 10
deus-oculus health --url http://localhost:8080
```

### API Server + Web Dashboard

```bash
deus-oculus serve --port 8080
# Open http://localhost:8080 in any browser
# Installable as app on iOS, Android, Windows, macOS, Linux
```

### Docker

```bash
docker compose up --build
# Dashboard: http://localhost:8080
```

## API Endpoints

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `GET` | `/` | None | Web dashboard (PWA) |
| `GET` | `/health` | None | Liveness probe |
| `GET` | `/ready` | None | Readiness (DB check) |
| `GET` | `/metrics` | None | Prometheus metrics |
| `GET` | `/v1/posture` | None | Live security posture |
| `GET` | `/openapi.json` | None | OpenAPI 3.0 spec |
| `POST` | `/v1/decisions` | JWT | Evaluate transaction |
| `POST` | `/v1/decisions/batch` | JWT | Batch evaluation |
| `GET` | `/v1/decisions?transactionId=...` | JWT | Retrieve decision |
| `GET` | `/v1/decisions/recent?limit=...` | JWT | Recent decisions |
| `GET` | `/v1/audit/recent?limit=...` | JWT | Audit trail |

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    HTTP API Layer (api.py)                    │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌─────────────┐ │
│  │JWT Auth  │  │Rate Limit│  │CORS      │  │Defense      │ │
│  │(auth.py) │  │(Redis/   │  │Middleware │  │Orchestrator │ │
│  │          │  │ Memory)  │  │          │  │(adaptive)   │ │
│  └──────────┘  └──────────┘  └──────────┘  └─────────────┘ │
├─────────────────────────────────────────────────────────────┤
│                  Decision Engine (engine.py)                  │
│  ┌──────────────────────┐  ┌─────────────────────────────┐  │
│  │Rule Processors (5)   │  │AI Advisory Service          │  │
│  │ Velocity, Amount,    │  │ offline → shadow → advisory │  │
│  │ Geographic, Time,    │  │ → gated (4 modes)           │  │
│  │ Identity             │  │                             │  │
│  └──────────────────────┘  └─────────────────────────────┘  │
├─────────────────────────────────────────────────────────────┤
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌────────────┐ │
│  │PostgreSQL│  │Audit     │  │Event Bus │  │PQC Crypto  │ │
│  │+ SQLite  │  │Gateway   │  │(webhooks)│  │(hybrid)    │ │
│  │(pooled)  │  │(blockchain)│ │          │  │            │ │
│  └──────────┘  └──────────┘  └──────────┘  └────────────┘ │
└─────────────────────────────────────────────────────────────┘
```

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `DEUS_OCULUS_JWT_SECRET` | `dev-jwt-secret` | JWT signing secret (**change in production**) |
| `DEUS_OCULUS_DB_URL` | — | PostgreSQL DSN (enables Postgres mode) |
| `DEUS_OCULUS_REDIS_URL` | — | Redis URL (enables distributed rate limiting) |
| `DEUS_OCULUS_DB_BACKEND` | `sqlite` | Database backend (`sqlite` or `postgres`) |
| `DEUS_OCULUS_RATE_LIMIT` | `120` | Requests per minute per tenant |

## Development

```bash
pip install -e ".[dev]"

# Run tests (169 total)
python -m pytest tests/ -q

# Lint + type check
ruff check src/ tests/
mypy src/

# Performance benchmark
python scripts/benchmark.py --rps 50 --duration 10
```

## Testing

| Test File | Count | Coverage |
|-----------|-------|----------|
| `test_rules.py` | 23 | Rule processors, typology aggregation |
| `test_pqc.py` | 24 | Post-quantum crypto, hashing, key management |
| `test_defense.py` | 20 | Adaptive defense, threat tracking, posture |
| `test_engine.py` | 16 | Decision engine integration |
| `test_toolkit.py` | 11 | Terminal CLI commands |
| `test_health.py` | 7 | Health probes |
| `test_validation.py` | 13 | Request validation |
| + 8 more files | 55 | AI, webhooks, events, logging, CORS, rate limits |

## Deployment

```bash
# Kubernetes (Kustomize)
kubectl apply -k deploy/kubernetes/overlays/production

# Helm
helm install deus-oculus deploy/helm/deus-oculus/

# Terraform
cd deploy/terraform && terraform init && terraform apply

# Docker
docker compose up --build
```

## License

[Apache 2.0](LICENSE)
