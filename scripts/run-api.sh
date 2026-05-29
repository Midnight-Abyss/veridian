#!/usr/bin/env bash
set -euo pipefail

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8080}"
DB_PATH="${DB_PATH:-./data/veridian.db}"
API_KEY="${VERIDIAN_API_KEY:-dev-api-key}"
RATE_LIMIT="${RATE_LIMIT_PER_MINUTE:-120}"
JWT_SECRET="${VERIDIAN_JWT_SECRET:-dev-jwt-secret}"
JWT_ISSUER="${VERIDIAN_JWT_ISSUER:-veridian}"
JWT_AUDIENCE="${VERIDIAN_JWT_AUDIENCE:-veridian-api}"

mkdir -p "$(dirname "$DB_PATH")"
PYTHONPATH=src python -m veridian.api \
  --host "$HOST" \
  --port "$PORT" \
  --db-path "$DB_PATH" \
  --api-key "$API_KEY" \
  --rate-limit-per-minute "$RATE_LIMIT" \
  --jwt-secret "$JWT_SECRET" \
  --jwt-issuer "$JWT_ISSUER" \
  --jwt-audience "$JWT_AUDIENCE"
