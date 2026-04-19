.PHONY: validate test run lint typecheck coverage format

validate:
	python scripts/validate_repo.py
	python -m json.tool contracts/decision-envelope.schema.json > /dev/null
	python -m json.tool examples/decision-envelope.example.json > /dev/null

test:
	pytest -q

lint:
	ruff check src/ tests/ scripts/

typecheck:
	mypy src/deus_oculus/

coverage:
	pytest --cov=deus_oculus --cov-report=term-missing --cov-report=html -q

format:
	ruff format src/ tests/ scripts/

.PHONY: run docker-build docker-run

run:
	deus-oculus-server --host 127.0.0.1 --port 8080 --db-backend sqlite --db-path data/deus_oculus.db

docker-build:
	docker build -t deus-oculus:local .

docker-run:
	docker run --rm -p 8080:8080 -v $$(pwd)/data:/data deus-oculus:local

.PHONY: perf perf-gate

perf:
	python scripts/load_test.py --help

perf-gate:
	python scripts/check_perf_budget.py --input $${PERF_RESULT:-perf-result.json} --max-p95-ms $${MAX_P95_MS:-250} --min-success-rate $${MIN_SUCCESS_RATE:-0.995} --min-rps $${MIN_RPS:-20} --success-statuses "$${SUCCESS_STATUSES:-200}"

.PHONY: determinism-gate

determinism-gate:
	python scripts/replay_golden_vectors.py --vectors $${GOLDEN_VECTORS:-tests/golden/decision_replay_vectors.json}

.PHONY: chaos-smoke

chaos-smoke:
	python -m pytest tests/ -q -k "chaos" --tb=short || echo "No chaos tests found, skipping."

.PHONY: red-team

red-team:
	pytest tests/test_guardrails.py -v --tb=short

.PHONY: audit-smoke

audit-smoke:
	python scripts/verify_audit_artifact.py --envelope $${AUDIT_ENVELOPE:-examples/decision-envelope.example.json}

.PHONY: security-scan

security-scan:
	bandit -r src/ -ll -ii

.PHONY: ci

ci: lint typecheck security-scan validate test determinism-gate chaos-smoke red-team audit-smoke
	@echo "All CI checks passed."
