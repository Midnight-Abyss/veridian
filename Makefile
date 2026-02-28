.PHONY: validate

validate:
	python scripts/validate_repo.py
	python -m json.tool contracts/decision-envelope.schema.json > /dev/null
	python -m json.tool examples/decision-envelope.example.json > /dev/null

.PHONY: test

test:
	PYTHONPATH=src python -m unittest discover -s tests -p "test_*.py"

.PHONY: run docker-build docker-run

run:
	./scripts/run-api.sh

docker-build:
	docker build -t deus-oculus:local .

docker-run:
	docker run --rm -p 8080:8080 -v $$(pwd)/data:/data deus-oculus:local

.PHONY: perf

perf:
	python scripts/load_test.py --help
