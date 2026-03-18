.PHONY: validate

validate:
	python scripts/validate_repo.py
	python -m json.tool contracts/decision-envelope.schema.json > /dev/null
	python -m json.tool examples/decision-envelope.example.json > /dev/null

.PHONY: test

test:
	pytest -q

.PHONY: run docker-build docker-run

run:
	./scripts/run-api.sh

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

.PHONY: audit-smoke

audit-smoke:
	python scripts/verify_audit_artifact.py --envelope $${AUDIT_ENVELOPE:-examples/decision-envelope.example.json}

.PHONY: ci-gates

ci-gates:
	make validate
	make determinism-gate
	make audit-smoke
	make test
