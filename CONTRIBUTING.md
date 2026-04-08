# Contributing to Deus Oculus

Thank you for your interest in contributing to Deus Oculus! This document provides guidelines and instructions for contributing.

## Architecture Overview

```
┌──────────────────────────────────────────────────────────────┐
│                     HTTP Layer (api.py)                       │
│  ┌─────────┐  ┌──────────────┐  ┌────────────────────────┐  │
│  │  Auth    │  │  Rate Limit  │  │  CORS / Middleware      │  │
│  │ (JWT +   │  │ (In-memory / │  │  (json_response,       │  │
│  │  APIKey) │  │   Redis)     │  │   metrics, headers)    │  │
│  └────┬─────┘  └──────┬───────┘  └────────────┬───────────┘  │
│       └───────────────┼───────────────────────┘              │
│                       ▼                                      │
│            ┌──────────────────┐                               │
│            │  Decision Engine │  engine.py + rules.py         │
│            │  (evaluate_with_ │  5 rules + TypologyAggregator │
│            │   rules)         │                               │
│            └────────┬─────────┘                               │
│                     ▼                                        │
│  ┌──────────────────────────────────────────────────────┐    │
│  │  Architecture Layer                                    │    │
│  │  ┌──────────┐  ┌──────────────┐  ┌───────────────┐   │    │
│  │  │Orchestr. │  │AI Advisory   │  │ Audit Gateway │   │    │
│  │  │          │  │(4 modes)     │  │ (Blockchain)  │   │    │
│  │  └──────────┘  └──────────────┘  └───────────────┘   │    │
│  └──────────────────────────────────────────────────────┘    │
│                     ▼                                        │
│  ┌──────────────────────────────────────────────────────┐    │
│  │  Persistence (repositories.py)                        │    │
│  │  SQLite (dev) │ PostgreSQL + Pool (prod)              │    │
│  └──────────────────────────────────────────────────────┘    │
│                     ▼                                        │
│  ┌──────────────────────────────────────────────────────┐    │
│  │  Integration Layer                                     │    │
│  │  Webhooks (Jira/ServiceNow) │ Event Bus (async)       │    │
│  └──────────────────────────────────────────────────────┘    │
└──────────────────────────────────────────────────────────────┘
```

## Development Setup

### Prerequisites

- Python 3.11+
- Git
- (Optional) Docker, PostgreSQL, Redis for full-stack dev

### Getting Started

```bash
# Clone the repository
git clone https://github.com/Abyssal-Genesis/deus_oculus.git
cd deus_oculus

# Create a virtual environment
python -m venv .venv
source .venv/bin/activate  # Linux/macOS
# or: .venv\Scripts\activate  # Windows

# Install in development mode with all dependencies
pip install -e ".[dev,postgres,redis,migrations]"

# Install pre-commit hooks
pip install pre-commit
pre-commit install
```

### Running Tests

```bash
# Run all tests
make test

# Run with coverage
make coverage

# Run specific test file
pytest tests/test_rules.py -v

# Run only fast unit tests (skip integration)
pytest tests/ -v --ignore=tests/test_postgres_integration.py
```

### Running the Server Locally

```bash
# SQLite (default, zero-config)
python -m deus_oculus.api \
  --host 127.0.0.1 \
  --port 8080 \
  --jwt-secret your-secret-here

# PostgreSQL
export DEUS_OCULUS_DB_URL="postgresql://user:pass@localhost:5432/deus_oculus"
python -m deus_oculus.api \
  --db-backend postgres \
  --jwt-secret your-secret-here

# Docker Compose (full stack)
docker compose up --build
```

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `DEUS_OCULUS_JWT_SECRET` | `dev-jwt-secret` | JWT signing key (**must** change in prod) |
| `DEUS_OCULUS_DB_URL` | — | PostgreSQL connection string |
| `DEUS_OCULUS_ALLOWED_TENANTS` | — | CSV of allowed tenant IDs |
| `DEUS_OCULUS_ALLOWED_SCOPES` | — | CSV of allowed JWT scopes |

## Project Structure

```
src/deus_oculus/
├── __init__.py          # Package exports
├── api.py               # HTTP handler layer
├── auth.py              # JWT + legacy API key authentication
├── cli.py               # CLI for local decision evaluation
├── config.py            # Service configuration & CLI parsing
├── engine.py            # Deterministic + advisory decision engine
├── events.py            # Event streaming bus (InMemory / Async)
├── logging.py           # Structured JSON logging with correlation IDs
├── middleware.py         # Rate limiting, metrics, CORS, response helpers
├── rate_limit.py        # Redis-backed rate limiter with fallback
├── repositories.py      # SQLite + PostgreSQL persistence (pooled)
├── rules.py             # Rule processor framework & fraud detection
├── webhooks.py          # Case management webhook dispatcher
└── architecture/        # AI advisory, audit gateway, orchestrator
    ├── ai_advisory.py
    ├── audit_gateway.py
    ├── contracts.py
    ├── event_director.py
    └── orchestrator.py

deploy/
├── kubernetes/          # Kustomize base + staging/production overlays
└── terraform/           # IaC modules (network, compute, data, observability)

tests/                   # 78+ tests across 10+ test files
docs/                    # OpenAPI spec, ADRs, deployment guides
```

## Coding Standards

### Style
- **Line length**: 140 characters max
- **Formatting**: `ruff format` before committing (enforced by pre-commit)
- **Imports**: Absolute imports from `deus_oculus.*`
- **Type hints**: Required on all new functions
- **Logging**: Use `from deus_oculus.logging import get_logger` — never `print()`

### Testing
- All new features must include tests
- Tests go in `tests/` with `test_` prefix
- Use `class Test*:` style (pytest-native, no `unittest.TestCase` needed)
- Golden vector tests must remain deterministic

### Commits
- Use [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `docs:`, `refactor:`, `test:`
- Reference issue numbers where applicable
- Keep commits focused on a single concern

## Pull Request Checklist

- [ ] Branch from `main`, named `feat/`, `fix/`, or `docs/`
- [ ] All tests pass (`make test`)
- [ ] Code quality passes (`make ci`)
- [ ] New code has type annotations
- [ ] New features include tests
- [ ] Structured logging used (no `print()`)
- [ ] CHANGELOG.md updated if user-facing
- [ ] ADR created for architectural changes

## Security

- Never commit secrets or API keys
- Report security vulnerabilities privately (do not open public issues)
- JWT secrets must be configurable via environment variables
- The system rejects default dev secrets at startup with warnings
- Pre-commit hooks include `detect-secrets` scanning
