# Changelog

All notable changes to Deus Oculus are documented in this file.

## [0.2.0] — 2026-04-01

### Added

- **Rule Processor Framework** (`rules.py`): Pluggable rule engine with 5 built-in fraud detection rules:
  - `VelocityRule` — transaction velocity detection
  - `AmountThresholdRule` — anomalous amount flagging
  - `GeographicAnomalyRule` — geographic inconsistency detection
  - `TimePatternRule` — temporal pattern analysis
  - `IdentityMismatchRule` — identity verification checks
- **Typology Aggregator**: Computes composite scores from individual rule signals
- **`evaluate_with_rules()`**: Enhanced evaluation endpoint with rule-level detail
- **PyJWT integration** (`auth.py`): Replaced hand-rolled JWT parsing with battle-tested PyJWT library
- **Modular architecture**: Split 1,412-line `api.py` monolith into focused modules:
  - `config.py` — service configuration and CLI parsing
  - `auth.py` — JWT and legacy API key authentication
  - `repositories.py` — SQLite and PostgreSQL persistence
  - `middleware.py` — rate limiting, metrics, response helpers
  - `rules.py` — rule processor framework
- **Security hardening**:
  - Startup warnings for insecure default secrets
  - Non-root Docker user (`appuser:1001`)
  - Multi-stage Docker build for smaller images
  - Docker HEALTHCHECK directive
- **CI quality gates**:
  - `ruff` linting with project-specific configuration
  - `mypy` type checking
  - `pytest --cov` coverage with threshold enforcement
- **Developer experience**:
  - `requirements.txt` and `requirements-dev.txt` for reproducible installs
  - `CONTRIBUTING.md` with setup and PR guidelines
  - Unified `make ci` target for all checks
  - `make lint`, `make typecheck`, `make coverage`, `make format` targets
- **Graceful shutdown**: SIGTERM/SIGINT signal handling for clean container stops

### Changed

- Bumped version to 0.2.0
- Docker Compose: removed deprecated `version` key, added healthcheck, restart policy, resource limits
- Dockerfile: multi-stage build, non-root user, healthcheck
- `engine.py`: integrated with rule engine for enhanced fraud pattern detection
- CI pipeline: added linting, type checking, and coverage steps

### Fixed

- JWT validation now uses PyJWT with proper algorithm verification (was hand-rolled)
- Docker container no longer runs as root

## [0.1.0] — Initial Release

### Added

- Deterministic decision engine with Tazama-compatible real-time decisioning
- HTTP API with health, readiness, metrics, and OpenAPI endpoints
- JWT authentication with HS256 and legacy API key support
- SQLite and PostgreSQL persistence backends
- Tenant-aware idempotent write semantics
- Batch decisioning endpoint
- Per-tenant rate limiting
- Prometheus-style metrics
- Canonical JSON artifact hashing for audit integrity
- Architecture scaffold with orchestrator, event director, AI advisory, and audit gateway
- Golden vector deterministic replay
- Load test harness with CI performance budget gate
- Docker and Docker Compose support
- Platform-independent launchers (bash, CMD, PowerShell)
- Architecture Decision Records (ADR-0001 through ADR-0003)
