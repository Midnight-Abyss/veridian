# Cloud experiment map

## P0 — Deployment readiness
- Easy: dependency/environment contract and migration preflight.
- Easy: container health/readiness and graceful shutdown verification.
- Medium: compare App Runner with ECS Fargate for persistent ASGI; Compose remains baseline.
- Hard: staging deployment with private DB, secrets, TLS, rollback and load tests.

## P1 — Data and orchestration
- Easy: validate migrations against disposable PostgreSQL.
- Medium: compare Aurora PostgreSQL with Neon/Supabase; preserve transactions and tenant scope.
- Medium: Step Functions for durable workflows; SQS for background jobs.
- Hard: multi-AZ recovery, backup/restore, audit reconciliation and SLOs.

## P2 — Observability and governance
CloudWatch/X-Ray vs OpenTelemetry/Grafana; IAM task roles, Secrets Manager, KMS; Well-Architected review and budgets.

## Non-absolute path
Container/preflight work before host selection. App Runner for simpler managed web deployment; ECS Fargate when network/sidecar/control needs justify it. No banking data or production secrets in experiments.

## Acceptance
Migration dry-run, tenant isolation, private database, externalized secrets, health checks, rollback, restore test and spend controls.