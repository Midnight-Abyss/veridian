#!/usr/bin/env bash
set -euo pipefail

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8080}"
DB_PATH="${DB_PATH:-./data/deus_oculus.db}"
API_KEY="${DEUS_OCULUS_API_KEY:-dev-api-key}"
RATE_LIMIT="${RATE_LIMIT_PER_MINUTE:-120}"
JWT_SECRET="${DEUS_OCULUS_JWT_SECRET:-dev-jwt-secret}"
JWT_ISSUER="${DEUS_OCULUS_JWT_ISSUER:-deus-oculus}"
JWT_AUDIENCE="${DEUS_OCULUS_JWT_AUDIENCE:-deus-oculus-api}"

mkdir -p "$(dirname "$DB_PATH")"
PYTHONPATH=src python -m deus_oculus.api \
  --host "$HOST" \
  --port "$PORT" \
  --db-path "$DB_PATH" \
  --api-key "$API_KEY" \
  --rate-limit-per-minute "$RATE_LIMIT" \
  --jwt-secret "$JWT_SECRET" \
  --jwt-issuer "$JWT_ISSUER" \
  --jwt-audience "$JWT_AUDIENCE"
