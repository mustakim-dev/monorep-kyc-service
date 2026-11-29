# FEONK KYC/KYB Backend

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688.svg)](https://fastapi.tiangolo.com/)
[![Docker](https://img.shields.io/badge/Docker-Lite%20%7C%20Full-2496ED.svg)](https://www.docker.com/)
[![Tests](https://img.shields.io/badge/tests-78%20passing-brightgreen.svg)](#test-and-quality-status)

FEONK KYC is a backend-only, multi-tenant KYC/KYB verification platform built with FastAPI, SQLAlchemy, PostgreSQL/SQLite, Redis, S3-compatible storage, and optional Kafka workers.

It is not a reviewer frontend. Browser testing is available through the built-in `/console`, while backend clients integrate through OpenAPI 3.1 and the TypeScript integration kit in `packages/frontend-integration-kit/`.

## What is implemented

| Area | Current implementation |
|---|---|
| Application lifecycle | DRAFT, SUBMITTED, IN_REVIEW, PENDING_SECOND_APPROVAL, SENIOR_REVIEW, REQUIRES_INFO, SAMPLED_AUDIT, APPROVED, REJECTED, ESCALATED |
| Authentication and RBAC | HS256 JWT, API-key parsing, development fallback, role and permission dependencies |
| Multi-tenancy | `X-Tenant-ID`, tenant context binding, tenant-filtered database operations, and tenant-partitioned storage paths |
| Mutation safety | Optimistic `version` locking, database transactions, and `Idempotency-Key` response caching |
| Compliance governance | Maker-checker, five review actions, reviewer leases, dual approval, QA sampling, and risk override evidence |
| Documents | Direct multipart upload, presigned upload/download URLs, SHA-256, metadata, virus-scan stub, and storage metadata |
| OCR and forensics | Tesseract-based extraction, PAN/Aadhaar-oriented parsing, MIME and binary checks, editing-signature detection, and ID-1 ratio checks |
| Verification providers | Mock/sandbox/live provider abstractions, PAN, Cashfree, Income Tax SOAP, DigiLocker, Aadhaar QR/XML-related flows |
| Risk engine | 0-100 risk score, risk tiers, PEP/sanctions signals, and explainable trigger data |
| Audit evidence | HMAC hash chain, sequence numbers, tamper verifier, checkpoints, and review/document/provider provenance |
| Async processing | Transactional outbox, retry counters, pending/failed/dispatched states, and sync or worker relay |
| Operations | Prometheus `/metrics`, queue/SLA endpoints, JSON logging sanitizer, Loki/Promtail, Grafana, and Kafka UI |

Full implementation details and deployment caveats are in [Architecture](docs/ARCHITECTURE.md) and [Completion Status](docs/COMPLETION_STATUS.md).

## Architecture at a glance

```mermaid
flowchart LR
    Client["Backend Client / Developer Console"]

    subgraph Edge["API ingress"]
        LB["Optional external load balancer"]
        API["FastAPI API replicas"]
        Tenant["Tenant isolation middleware"]
        Idempotency["Idempotency middleware"]
        Logging["Correlation ID and PII-safe logging"]
    end

    subgraph Core["Application core"]
        Apps["Applications and state engine"]
        Reviews["Reviews and maker-checker"]
        Docs["Document pipeline and forensics"]
        OCR["OCR service"]
        Risk["Risk engine"]
        Providers["PAN / Aadhaar / DigiLocker providers"]
    end

    subgraph Data["Persistence"]
        DB[("PostgreSQL or SQLite")]
        Redis[("Redis cache / future shared idempotency")]
        S3[("S3 / MinIO object storage")]
        Outbox[("Transactional outbox")]
        Audit[("Tamper-evident audit chain")]
    end

    subgraph Async["Asynchronous processing"]
        Kafka["Kafka in full profile"]
        OCRWorker["OCR worker"]
        AuditWorker["Audit worker"]
    end

    subgraph Observability["Observability"]
        Prometheus["Prometheus"]
        Grafana["Grafana"]
        Loki["Loki"]
        KafkaUI["Kafka UI"]
    end

    Client --> LB --> API
    API --> Tenant --> Idempotency --> Logging
    Logging --> Apps
    Logging --> Reviews
    Logging --> Docs --> OCR
    Apps --> Risk --> Providers
    Apps --> DB
    Apps --> Audit
    Docs --> S3
    Apps --> Outbox
    Outbox -. sync_dev or relay .-> OCRWorker
    Outbox -. async_kafka .-> Kafka --> OCRWorker
    OCRWorker --> DB
    AuditWorker --> Audit
    API --> Prometheus
    API --> Loki
    Prometheus --> Grafana
    Loki --> Grafana
```

## Run locally

### Zero-config API

```bash
python3 -m pip install -e .
python3 -m uvicorn services.api.src.main:app --host 127.0.0.1 --port 8000 --reload
```

The default local database is configured by [config.py](services/api/src/config.py) and can use SQLite or PostgreSQL.

Open:

- Developer console: `http://127.0.0.1:8000/console`
- Swagger: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`
- OpenAPI: `http://127.0.0.1:8000/openapi.json`
- Health: `http://127.0.0.1:8000/health`
- Metrics: `http://127.0.0.1:8000/metrics`

### Docker lite

```bash
make up-lite
docker compose logs -f feonk-api
```

Lite includes the API, PostgreSQL 16, Redis 7, and S3Mock/MinIO-compatible storage.

### Docker full

```bash
make up-full
```

Full adds Kafka/KRaft, worker daemons, Prometheus, Grafana, Loki, Promtail, and Kafka UI.

### Monitoring only

```bash
make up-monitoring
```

| Service | Local endpoint |
|---|---|
| Grafana | `http://localhost:3000` |
| Prometheus | `http://localhost:9090` |
| Loki | `http://localhost:3100` |
| Kafka UI | `http://localhost:8085` |

Grafana development credentials are `admin` / `admin`; they must be replaced before deployment.

## Authentication and tenant headers

Protected APIs accept:

```http
Authorization: Bearer <JWT>
X-Tenant-ID: tenant-demo-fintech
Idempotency-Key: <unique-client-key>
X-Correlation-ID: <optional-correlation-id>
```

`X-API-Key` is also supported for service accounts in the API-key format `feonk_<mode>_<tenant_id>_<secret>`.

JWT claims must agree with `X-Tenant-ID`. Development fallback only works with `FEONK_ENV=development`.

For real production deployment:

- Use a secret JWT signing key and a validated identity provider or API gateway.
- Disable development-token and development-fallback behavior.
- Terminate TLS at the ingress/load balancer.
- Replace the default PII and audit HMAC keys.
- Do not expose PostgreSQL, Redis, MinIO, Loki, Kafka, or Grafana directly to the internet.

## API surface

| Group | Main operations |
|---|---|
| Applications | Create, read, decrypt PII, submit, and submit decision |
| Documents | Multipart upload, presigned upload, upload confirmation, download URL, list, and metadata |
| Verifications | Trigger/list provider verification, requiring a non-quarantined document |
| OCR | Scan a document and return extracted fields and forensics |
| Risk | Assess application risk |
| Reviews | Queue health, lock, unlock, and five-action decision flow |
| DigiLocker | Authorization, callback, OTP request, and OTP verification |
| Health | `/health`, `/api/v1/health`, `/metrics`, and OpenAPI |

The generated contract is the source of truth:

- Runtime: `/openapi.json`
- Repository copy: [openapi.json](packages/frontend-integration-kit/openapi.json)
- TypeScript client: [frontend integration kit](packages/frontend-integration-kit/)

## Idempotency and concurrency

Mutation endpoints accept `Idempotency-Key`.

- The current cache is process-local memory. It is not replicated across API instances.
- Redis is available in Docker but is not yet the shared idempotency implementation.
- Production API replicas require shared database-backed or Redis-backed idempotency with a TTL.
- Workflow changes use optimistic versions and transaction assertions.
- Review and lock operations use application and lease logic to prevent conflicting decisions.

## Load balancing and scaling

The API is stateless in the HTTP data path, but the current Compose file starts a single API instance and has no in-container reverse proxy. Scaling requires external infrastructure.

Recommended production topology:

```text
Internet
  -> TLS load balancer / API gateway
  -> FEONK API replica 1
  -> FEONK API replica N
       -> PostgreSQL primary + replicas
       -> Redis shared idempotency/cache
       -> S3-compatible object storage
       -> Kafka
       -> worker pools
       -> Prometheus / Loki / Grafana
```

Before horizontal scaling:

1. Move idempotency from process memory to Redis/database.
2. Validate sticky-session independence; none is required.
3. Use database read replicas only for read-safe operations.
4. Use a minimum of two API replicas and multiple workers.
5. Configure connection pools and Postgres `pool_pre_ping`.
6. Configure upstream retries, request timeouts, and circuit breakers.
7. Run readiness checks against database and required storage dependencies.

Kafka and Redis health are not fully represented by the current `/health` response. Treat `/health` as liveness and implement dependency-aware readiness before load-balancer routing.

## Exceptions and failure handling

| Failure | Behavior |
|---|---|
| Missing tenant header | HTTP 400 with a JSON detail |
| Authentication failure | HTTP 401 |
| Tenant credential mismatch or role denial | HTTP 403 |
| Missing/invalid request fields | HTTP 422 from request validation |
| Missing document before verification | HTTP 400 |
| Illegal workflow transition | HTTP 422 |
| Concurrent version conflict | HTTP conflict/error from state transition logic |
| Provider timeout or failure | Provider result/circuit-breaker state and audit evidence |
| Database/startup failure | Startup continues where local behavior allows; full dependency readiness must be added for production |
| Unexpected exception | Global JSON 500 with stack trace suppressed from the response |

Structured JSON logs include correlation and tenant context and apply PAN, Aadhaar, email, phone, bearer, secret, and password redaction. Add centralized tracing and alert routes before production.

## Environment variables

Key variables:

```dotenv
FEONK_ENV=development
FEONK_PROFILE=lite
FEONK_EXECUTION_MODE=sync_dev
POSTGRES_URL=postgresql+asyncpg://feonk_user:feonk_secret_pass@localhost:5432/feonk_kyc
REDIS_URL=redis://localhost:6379/0
MINIO_ENDPOINT=localhost:9000
MINIO_ACCESS_KEY=feonk_minio
MINIO_SECRET_KEY=change-me
MINIO_BUCKET=feonk-documents
MINIO_SECURE=false
PII_MASTER_KEY=change-me-to-a-32-byte-secret
AUDIT_HMAC_KEY=change-me
JWT_SECRET=change-me
PAN_PROVIDER_MODE=sandbox
PAN_PROVIDER_GATEWAY=cashfree
CASHFREE_APP_ID=
CASHFREE_SECRET_KEY=
INCOME_TAX_MODE=sandbox
DIGILOCKER_PROVIDER_MODE=sandbox
KAFKA_BOOTSTRAP_SERVERS=localhost:9092
```

Never commit real credentials or use default container secrets outside development.

## Test and quality status

```bash
python3 -m pytest tests -q
python3 -m pytest tests/concurrency -v
python3 -m pytest tests/unit/test_audit_chain.py tests/unit/test_audit_tamper_detection.py -v
```

Verified baseline: **78 tests passing**.

Validation areas include:

- tenant isolation
- JWT/RBAC
- state transitions
- document pipeline
- OCR and forensics
- provider and circuit breakers
- risk engine
- outbox
- audit chain and tampering
- logging redaction
- operational governance
- concurrent decisions
- full lifecycle integration

The test suite does not replace production readiness testing for real provider credentials, PostgreSQL restore, load balancing, HA Redis/Kafka, external TLS, or disaster recovery.

## Documentation index

- [Architecture](docs/ARCHITECTURE.md)
- [Completion status](docs/COMPLETION_STATUS.md)
- [How it works](docs/how_it_works.md)
- [Logging and observability](docs/logging_and_observability.md)
- [Testing strategy](docs/testing_strategy.md)
- [Known limitations](docs/reports/10_known_limitations_register.md)
- [Frontend integration kit](packages/frontend-integration-kit/README.md)
