# FEONK Architecture

FEONK is a multi-tenant FastAPI backend for KYC/KYB identity verification and real-time ML transaction fraud scoring.

## Architectural Layers
1. **Ingress & Middleware (`services/api/src/main.py`, `middleware/`):**
   - `TenantMiddleware`: Enforces `X-Tenant-ID` alignment with JWT/API key claims on protected routes.
   - `IdempotencyMiddleware`: Redis-backed (`idemp:<tenant>:<method>:<path>:<key>`) with memory fallback.
   - `RequestLogger`: Structured JSON logging scrubbed by `logging_sanitizer.py`.
2. **Domain & Application Layer (`api/v1/`, `core/`, `kyb/`, `fraud/`):**
   - Separate KYC risk scoring (`core/risk_engine.py`) and transaction fraud ML scoring (`fraud/`).
   - Independent provider adapters (`core/providers.py`) protected by `CircuitBreaker`.
3. **Persistence & Eventing (`models/entities.py`, `core/outbox.py`):**
   - PostgreSQL (24 tables via SQLAlchemy + Alembic `001`–`006`), Redis, MinIO/S3, and Transactional Outbox (`outbox_messages`) relaying to Kafka or `sync_dev`.
