# deus_oculus

Deus Oculus is a fraud-intelligence platform blueprint built with **Tazama-compatible real-time decisioning** at its core.

## What this repository now contains

- Architecture specification and system views
- ADRs that lock critical design decisions
- Initial interface contract for decision envelopes
- Deployment skeletons for Kubernetes and Terraform
- A phased implementation roadmap
- Example decision envelope payload (`examples/`)
- Automated validation script and CI workflow (`scripts/`, `.github/workflows/`)
- CLI entrypoint for local decision evaluation (`python -m deus_oculus.cli`)

## Repository Structure

```text
contracts/               JSON schema contracts
  decision-envelope.schema.json

examples/
  decision-envelope.example.json

scripts/
  validate_repo.py

.github/workflows/
  validate.yml

docs/
  architecture/
    target-architecture.md
  adr/
    0001-core-decision-authority.md
    0002-ai-advisory-rollout.md
    0003-blockchain-audit-hashing.md
  implementation-roadmap.md

deploy/
  kubernetes/base/
    namespace.yaml
    tadproc-deployment.yaml
    ai-scorer-deployment.yaml
  terraform/
    main.tf
    modules/
      network/
      compute/
      data/
      observability/
    README.md
```

## Architecture scaffold package

To make system boundaries easy to review before full implementation, a code scaffold now exists at `src/deus_oculus/architecture/` with contracts, event routing, advisory AI boundary, audit gateway, and an orchestrator skeleton. See `docs/architecture/code-structure.md`.

## Core Concept

1. Keep deterministic rules/typologies authoritative for initial releases.
2. Add AI in advisory/shadow mode with reason codes and strict controls.
3. Record integrity proofs to blockchain (hashes/metadata only; no sensitive payloads).
4. Operate cloud-natively with observability and resilience from day one.

## Immediate Next Actions

1. Populate cloud-provider specific Terraform module implementations.
2. Implement transaction ingestion and rule execution services.
3. Expand load/perf test harness coverage and set CI regression thresholds.

Track milestone progress in `docs/implementation-roadmap.md` status checklist and map each milestone to concrete artifacts before opening production rollout PRs.

## Validation

Run local checks:

```bash
make validate
```

`make validate` now performs lightweight JSON Schema contract validation (including `additionalProperties`, required fields, enums, and numeric/string bounds) against `examples/decision-envelope.example.json`.


## Next executable step

A minimal Python decision engine prototype is available in `src/deus_oculus/engine.py` to demonstrate:
- deterministic authority (default)
- optional policy-gated AI influence
- canonical artifact hashing for audit integrity

Run:

```bash
make validate
make test
python -m deus_oculus.cli examples/decision-envelope.example.json
```


Quick load harness (requires a running API and valid JWT):

```bash
python scripts/load_test.py --base-url http://127.0.0.1:8080 --token <JWT_TOKEN> --tenant-id bank-a --requests 200 --concurrency 10 > perf-result.json
python scripts/check_perf_budget.py --input perf-result.json --max-p95-ms 250 --min-success-rate 0.995 --min-rps 20 --success-statuses 200
# or via Makefile defaults/overrides:
make perf-gate PERF_RESULT=perf-result.json MAX_P95_MS=250 MIN_SUCCESS_RATE=0.995 MIN_RPS=20 SUCCESS_STATUSES=200
```

A CI performance budget gate is now defined in `.github/workflows/perf-budget.yml` and runs load + budget checks on pull requests, publishing `perf-result.json` and API logs as artifacts for troubleshooting.

## Commercial baseline (now implemented)

This repo now includes a real HTTP service layer, not only a test prototype:

- `GET /health` for health checks
- `GET /ready` for readiness (database connectivity)
- `POST /v1/decisions` for decisioning (authenticated)
- `POST /v1/decisions/batch` for high-throughput batch decisioning
- `GET /v1/decisions?transactionId=...` for retrieval
- `GET /v1/decisions/recent?limit=...` for recent decision summaries
- `GET /v1/audit/recent?limit=...` for recent audit trail events
- SQLite-backed persistence of decisions
- tenant-aware idempotent replay behavior by `(tenantId, transactionId)`
- request correlation via `X-Request-Id`
- per-tenant in-memory rate limiting
- `GET /metrics` for Prometheus-style service metrics
- `GET /openapi.json` for machine-readable API contract

Run locally:

```bash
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
```

Single decision request example:

```bash
curl -sS -X POST http://127.0.0.1:8080/v1/decisions \
  -H "Authorization: Bearer <JWT_TOKEN>" \
  -H "X-Tenant-Id: bank-a" \
  -H "Content-Type: application/json" \
  --data @examples/decision-envelope.example.json
```

Batch request example:

```bash
cat <<'JSON' | curl -sS -X POST http://127.0.0.1:8080/v1/decisions/batch \
  -H "Authorization: Bearer <JWT_TOKEN>" \
  -H "X-Tenant-Id: bank-a" \
  -H "Content-Type: application/json" \
  --data @-
{"items":[{"transactionId":"tx-2026-100001","timestamp":"2026-02-27T12:00:00Z","deterministicScore":0.7,"typologies":[{"name":"velocity","score":0.7}],"ruleSignals":[{"ruleId":"velocity-24h","triggered":true}]}]}
JSON
```

## Platform-independent runtime options

- Linux/macOS app launcher: `scripts/run-api.sh`
- Windows CMD launcher: `scripts\run-api.cmd`
- Windows PowerShell launcher: `scripts/run-api.ps1`
- WSL launch path documented under `docs/platform/platform-independence.md`
- Container image and Docker Compose for cloud-style deployment (`Dockerfile`, `docker-compose.yml`)

Quick start:

```bash
make run
```

## JWT security

Protected endpoints validate HS256 JWT bearer tokens with issuer/audience/expiry checks and scope + tenant authorization.

Server-side auth constraints can further narrow both JWT and legacy API-key access. JWT callers are intersected with the service-wide tenant and scope allowlists. Legacy API-key callers now use the same request-time authorization and tenant checks as JWT callers, but with a second, explicit compatibility envelope of concrete tenant and scope allowlists plus optional endpoint restrictions. Wildcard access is not supported for tenants, scopes, or endpoints.

Environment variables:

- `DEUS_OCULUS_JWT_SECRET`
- `DEUS_OCULUS_JWT_ISSUER` (default `deus-oculus`)
- `DEUS_OCULUS_JWT_AUDIENCE` (default `deus-oculus-api`)
- `DEUS_OCULUS_ALLOWED_TENANTS` / `--allowed-tenants` as a comma-separated tenant allowlist, for example `bank-a,bank-b`
- `DEUS_OCULUS_ALLOWED_SCOPES` / `--allowed-scopes` as a comma-separated scope allowlist, for example `decisions:read,decisions:write`
- `DEUS_OCULUS_ALLOW_AUDIT_READ` / `--allow-audit-read` (or `--no-allow-audit-read`) to explicitly permit or block the `audit:read` scope regardless of token contents
- `DEUS_OCULUS_ENABLE_LEGACY_API_KEY` or `--enable-legacy-api-key` to opt into compatibility mode
- `DEUS_OCULUS_API_KEY` and `DEUS_OCULUS_LEGACY_API_KEY_HEADER` (default header `X-API-Key`)
- `DEUS_OCULUS_LEGACY_API_KEY_ALLOWED_TENANTS` / `--legacy-api-key-allowed-tenants` as the legacy key's required tenant allowlist
- `DEUS_OCULUS_LEGACY_API_KEY_ALLOWED_SCOPES` / `--legacy-api-key-allowed-scopes` as the legacy key's required scope allowlist
- `DEUS_OCULUS_LEGACY_API_KEY_ALLOWED_ENDPOINTS` / `--legacy-api-key-allowed-endpoints` as an optional comma-separated list of exact protected endpoints, for example `GET /v1/decisions/recent,POST /v1/decisions`
- `DEUS_OCULUS_MAX_REQUEST_BYTES` / `--max-request-bytes` to cap POST payload sizes (default `1048576`)
- `DEUS_OCULUS_MAX_BATCH_ITEMS` / `--max-batch-items` to cap `/v1/decisions/batch` item counts (default `100`)

For compatibility with older deployments, `DEUS_OCULUS_LEGACY_API_KEY_TENANTS` and `DEUS_OCULUS_LEGACY_API_KEY_SCOPES` are still accepted as environment-variable and CLI aliases for the new legacy allowlists.

Example constrained legacy configuration:

```bash
python -m deus_oculus.api \
  --allowed-tenants bank-a \
  --allowed-scopes decisions:read,decisions:write \
  --no-allow-audit-read \
  --enable-legacy-api-key \
  --api-key legacy-secret \
  --legacy-api-key-header X-API-Key \
  --legacy-api-key-allowed-tenants bank-a \
  --legacy-api-key-allowed-scopes decisions:read,decisions:write \
  --legacy-api-key-allowed-endpoints GET\ /v1/decisions,GET\ /v1/decisions/recent,POST\ /v1/decisions
```

In that mode:

- JWTs are still limited to tenant `bank-a` and scopes `decisions:read` / `decisions:write`
- the legacy API key is also limited to tenant `bank-a` and scopes `decisions:read` / `decisions:write`
- the legacy API key can only call the three explicitly listed endpoints
- requests for any tenant other than `bank-a` are rejected
- endpoints requiring scopes outside `decisions:read` or `decisions:write` are rejected
- audit endpoints remain unavailable unless `audit:read` is in `--allowed-scopes` and audit reads are enabled with `--allow-audit-read`


## Data backend selection

The service now supports a pluggable repository backend:

- SQLite (default): `--db-backend sqlite --db-path ./data/deus_oculus.db`
- PostgreSQL: `--db-backend postgres --db-url <postgres_dsn>` (requires `psycopg` runtime dependency)

See `docs/data-layer.md` for rollout notes.
