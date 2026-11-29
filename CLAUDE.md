# FEONK KYC — Backend Engineering Guidelines

Refer to [AGENTS.md](file:///Users/mustakimshaikh/Downloads/Ai-assiatant-KYC/AGENTS.md) for the complete **Backend Master Context (v2)**.

## Quick Reference for Autonomous Agents & Developers

1. **Scope:** Backend services, workers, storage, schemas, APIs, and Frontend Integration Kit. Do not implement external reviewer frontend UI. Use built-in `/console` for developer testing.
2. **Execution Modes & Docker Profiles:**
   - Zero-Config Laptop Dev: `python3 -m uvicorn services.api.src.main:app --host 127.0.0.1 --port 8000 --reload` (Uses SQLite in `.env`).
   - Default Lite Profile: `make up-lite` (API, Postgres 16, Redis 7, MinIO S3).
   - Observability Stack: `make up-monitoring` (Prometheus 9090, Grafana 3000, Loki 3100, Kafka UI 8085).
   - Full Production Profile: `make up-full` (+ Kafka, KRaft, OCR & Verification Workers, Monitoring).
3. **Core Mandates:**
   - **Concurrency:** Optimistic locking (`version` column), atomic transactions, idempotent endpoints (`Idempotency-Key`).
   - **Operational Governance:** Separation of Duties (Maker-Checker 403), Four-Eyes Dual Control on High-Risk/PEP, 5 Review Actions, 5–10% QA Sampling, 15m Lock Leases, Mandatory Written Reasons, Risk Override Tracking.
   - **Document Pipeline & Forensics:** Multipart direct file upload (`POST /upload`) and AWS SigV4 presigned URLs with real SHA-256 validation, antivirus scanning, and `DocumentForensicsEngine` detecting digital editing software (Photoshop, Canva, GIMP), ISO/IEC 7810 ID-1 aspect ratio verification, and PAN 5th-character surname cross-checks.
   - **Document Prerequisite Rule:** Verification strictly requires an uploaded, non-quarantined document (`HTTP 400 Bad Request` if missing), executing 3-way reconciliation (Form == Document OCR == Government Registry).
   - **Government Gateways:** Pluggable verification adapters with circuit breakers, deduplication caching, transparent sandbox execution, and live government gateway support (Surepass, Cashfree, Karza) via `PAN_PROVIDER_MODE=live` & `PAN_PROVIDER_API_KEY`.
   - **Test Suite:** 66 automated tests passing in ~1.2s (`python3 -m pytest tests -v`).
   - **Audit & Evidence:** Tamper-evident HMAC-SHA256 hash chain for all events, signed checkpoints, full evidence provenance.
   - **PII Protection:** AES-GCM-256 field encryption, separation of KMS keys from app secrets, zero PII in logs/traces.
   - **Observability:** Prometheus scraping at `/metrics`, Grafana dashboard at `:3000`, Loki structured logging at `:3100`, Kafka UI at `:8085`.
   - **Reliability:** Transactional outbox for all async jobs; lite mode marks jobs `pending_dispatch` without silent drops.
   - **Provider Integrations:** Pluggable providers with circuit breakers, timeout budgets, and deduplication cache.
   - **Governance:** OpenAPI 3.1 contract source of truth (`packages/frontend-integration-kit/openapi.json`).
