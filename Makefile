.PHONY: help up-lite up-full down test test-concurrency test-audit clean lint

help:
	@echo "FEONK KYC Platform Commands:"
	@echo "  make up-lite          - Run Lite profile (API, Postgres, Redis, MinIO) for 8GB dev machines"
	@echo "  make up-full          - Run Full profile (+ Kafka, OCR & Verification Workers) for 16GB+ machines"
	@echo "  make down             - Stop all containers"
	@echo "  make test             - Run unit and integration tests"
	@echo "  make test-concurrency - Run high-concurrency decision and race condition test suite"
	@echo "  make test-audit       - Run audit hash-chain and checkpoint tamper tests"

up-lite:
	docker-compose --profile lite up --build -d

up-full:
	docker-compose --profile full up --build -d

down:
	docker-compose --profile lite --profile full down

test:
	pytest tests/unit tests/integration -v

test-concurrency:
	pytest tests/concurrency -v

test-audit:
	pytest tests/unit/test_audit_chain.py -v

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
