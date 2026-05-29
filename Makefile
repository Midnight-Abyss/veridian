.PHONY: all build test clean run-bank run-cli lint fmt validate-infra py-test py-lint py-typecheck py-ci security-scan validate determinism-gate audit-smoke chaos-smoke

BINARY_BANK=bin/deus-oculus-bank
BINARY_CLI=bin/deus-oculus

all: build

build: build-bank build-cli

build-bank:
	@mkdir -p bin
	go build -o $(BINARY_BANK) ./cmd/bank

build-cli:
	@mkdir -p bin
	go build -o $(BINARY_CLI) ./cmd/deus-oculus

test:
	go test ./internal/... -v -cover

test-banking:
	go test ./internal/banking/... -v -cover

lint:
	golangci-lint run ./...

fmt:
	go fmt ./...

run-bank: build-bank
	$(BINARY_BANK)

run-cli: build-cli
	$(BINARY_CLI) --help

clean:
	rm -rf bin/

install-deps:
	go mod download
	go mod tidy

docker-build:
	docker build -t deus-oculus-bank:latest .

docker-run:
	docker run -p 8080:8080 deus-oculus-bank:latest

validate-infra:
	python scripts/validate_infra.py

py-test:
	python -m pytest tests/ -q --tb=short

py-lint:
	python -m ruff check src tests

py-typecheck:
	python -m mypy src tests --ignore-missing-imports

py-ci: py-lint py-typecheck py-test validate-infra

security-scan:
	bandit -r src/deus_oculus/ -s B101,B104,B106,B110,B112,B310,B311,B314,B405,B606,B615 -q

validate:
	python scripts/validate_repo.py

determinism-gate:
	python scripts/replay_golden_vectors.py

audit-smoke:
	python scripts/verify_audit_artifact.py

chaos-smoke:
	python -m pytest tests/test_phase13_14.py::test_chaos_monkey -v --tb=short
