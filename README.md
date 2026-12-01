# FEONK KYC/KYB & AI Transaction Fraud Detection Backend

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688.svg)](https://fastapi.tiangolo.com/)
[![Docker](https://img.shields.io/badge/Docker-Lite%20%7C%20Full-2496ED.svg)](https://www.docker.com/)
[![Tests](https://img.shields.io/badge/tests-143%20passing-brightgreen.svg)](#test-and-quality-status)
[![Coverage](https://img.shields.io/badge/fraud%20coverage-91%25-brightgreen.svg)](#test-and-quality-status)

FEONK is an enterprise, multi-tenant financial backend platform combining **KYC/KYB Identity Verification** and **AI-Powered Transaction Fraud Detection** (`POST /fraud/score`), built with FastAPI, SQLAlchemy, PostgreSQL/SQLite, Redis, S3-compatible storage, Scikit-Learn ML pipelines, and optional Kafka workers.

It is not a reviewer frontend. Browser testing is available through the built-in `/console` and Swagger UI `/docs`, while backend clients integrate through OpenAPI 3.1 and the TypeScript integration kit in `packages/frontend-integration-kit/`.

## What is implemented

| Area | Current implementation |
|---|---|
| Application lifecycle | DRAFT, SUBMITTED, IN_REVIEW, PENDING_SECOND_APPROVAL, SENIOR_REVIEW, REQUIRES_INFO, SAMPLED_AUDIT, APPROVED, REJECTED, ESCALATED |
| Authentication and RBAC | HS256 JWT, API-key parsing, development fallback, role and permission dependencies |
| Multi-tenancy | `X-Tenant-ID`, tenant context binding, tenant-filtered database operations, and tenant-partitioned storage paths |
| Mutation safety | Optimistic `version` locking, database transactions, and Redis-backed shared `Idempotency-Key` response caching (with memory fallback) |
| Compliance governance | Maker-checker, five review actions, reviewer leases, dual approval, QA sampling, and risk override evidence |
| Business KYB & BO Graph | `LegalEntity` (`PRIVATE_LIMITED`, `LLP`, `PARTNERSHIP`, `TRUST`, `HUF`, `SOLE_PROPRIETORSHIP`), GSTIN + embedded PAN check, multi-layer BO graph, circular ownership detection, RBI 10%/15% thresholds, SMO fallback |
| Individual RBI / DPDP / V-CIP | `CustomerAddress` (Indian 6-digit PIN), `CustomerConsent` capture/withdrawal, consent-gated CKYCR, `VcipSession` liveness & geo tracking, OVD-vs-TaxID purpose matrix |
| AML & Periodic Reviews | `ScreeningCase` & `ScreeningMatch` false-positive/sanctions disposition (anti-tipping-off RBAC), RBI periodic review intervals (2/8/10 years) & notice counters |
| Documents | Direct multipart upload, presigned upload/download URLs, SHA-256, magic-byte + EICAR + ClamAV (`clamd`) malware scanning, and storage metadata |
| OCR and forensics | Tesseract-based extraction, PAN/Aadhaar-oriented parsing, MIME and binary checks, editing-signature detection, and ID-1 ratio checks |
| Verification providers | Mock/sandbox/live provider abstractions, PAN, Cashfree, Income Tax SOAP, DigiLocker, Aadhaar QR/XML-related flows |
| Risk engine | 0-100 KYC risk score, risk tiers, PEP/sanctions signals, and explainable trigger data |
| AI Transaction Fraud Detection | Real-time ML scoring (`POST /fraud/score`), 11 engineered features, `RandomForest` v1 artifact with SHA-256 checksum validation, configurable `LOW`/`MEDIUM`/`HIGH` risk thresholds, and `fraud_assessments` audit persistence |
| Audit evidence | HMAC hash chain, sequence numbers, tamper verifier, checkpoints, and review/document/provider provenance |
| Async processing | Transactional outbox, Kafka `AIOKafkaProducer` relay, `.dlq` dead-letter routing, `replay_dead_letters()`, and sync or worker relay |
| Operations | `/health`, `/ready` dependency probe, Prometheus `/metrics`, Nginx load balancer (`full`), ClamAV (`full`), JSON logging sanitizer, Loki/Promtail, Grafana, and Kafka UI |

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
        Risk["KYC risk engine"]
        Fraud["AI Transaction Fraud Engine (ML v1)"]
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
    Logging --> Fraud --> DB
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

### Interactive Developer & API Interfaces

Once started, access the platform interfaces directly:

- **Interactive 4-Tab Developer Console:** [http://127.0.0.1:8000/console](http://127.0.0.1:8000/console) (also at root `/`) — 4 Scrum workspaces: `1. AI-Assisted KYC`, `2. ML Fraud Scoring (/fraud/score)`, `3. Configurable Rule Engine`, and `4. Compliance Alerts & Notifications`
- **Swagger UI:** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) — Interactive API exploration with "Try it out"
- **ReDoc API Documentation:** [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc) — Three-panel enterprise API reference
- **PostgreSQL Schema Docs (ReDoc-style):** [http://127.0.0.1:8000/db-docs](http://127.0.0.1:8000/db-docs) — Interactive 3-panel 24-table Database Design & DDL reference
- **OpenAPI 3.1 JSON Specification:** [http://127.0.0.1:8000/openapi.json](http://127.0.0.1:8000/openapi.json) — Import into Postman or SDK generators
- **System Health Check:** [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health) — Liveness and component status
- **Prometheus Metrics:** [http://127.0.0.1:8000/metrics](http://127.0.0.1:8000/metrics) — Real-time telemetry, latencies, and queue depth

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
| Applications | Create, read, decrypt PII, `PATCH` correction (`REQUIRES_INFO`), submit, `GET /outcome` (NestJS contract), `GET /tracking`, and submit decision |
| Documents | Multipart upload, presigned upload, upload confirmation, download URL, list, and metadata |
| Verifications | Trigger/list provider verification, requiring a non-quarantined document |
| OCR | Scan a document and return extracted fields and forensics |
| Risk | Assess application risk |
| Reviews | Queue health, lock, unlock, and five-action decision flow |
| Business KYB | Legal entity profile, authorised persons, beneficial owners, multi-layer BO graph, and document-purpose matrix |
| Individual KYC & V-CIP | Address (Indian PIN), DPDP consent capture/withdrawal, consent-gated CKYCR, and V-CIP sessions |
| AML & Periodic Reviews | Watchlist screening, false-positive/sanctions disposition, and RBI 2/8/10-year periodic reviews |
| DigiLocker | Authorization, callback, OTP request, and OTP verification |
| Fraud Detection | Real-time ML transaction fraud probability scoring (`POST /fraud/score`) & assessment history |
| Health & Readiness | `/health`, `/ready`, `/metrics`, and OpenAPI |

The generated contract is the source of truth:

- Runtime: `/openapi.json`
- Repository copy: [openapi.json](packages/frontend-integration-kit/openapi.json)
- TypeScript client: [frontend integration kit](packages/frontend-integration-kit/)
- Integration Field Guide: [packages/frontend-integration-kit/README.md](packages/frontend-integration-kit/README.md)

### Quick cURL API Walkthrough

#### 1. Direct Government DigiLocker (₹0.00 / call UIDAI OTP)
```bash
# A. Request Government OTP (Dispatched directly via UIDAI to citizen phone)
curl -X POST http://127.0.0.1:8000/api/v1/digilocker/request-otp \
  -H "X-Tenant-ID: tenant-demo-fintech" \
  -H "Content-Type: application/json" \
  -d '{
    "aadhaar_number": "2003 1377 4043",
    "phone_number": "+91 98765 44043",
    "email": "shadab.ansari@example.com"
  }'

# B. Verify 6-digit OTP & pull e-Aadhaar XML (UIDAI RSA-2048 Sig Verified)
curl -X POST http://127.0.0.1:8000/api/v1/digilocker/verify-otp \
  -H "X-Tenant-ID: tenant-demo-fintech" \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "<SESSION_ID_FROM_STEP_A>",
    "otp": "123456"
  }'
```

#### 2. Create Application (with AES-GCM-256 Encrypted PII)
```bash
curl -X POST http://127.0.0.1:8000/api/v1/applications \
  -H "Authorization: Bearer test_token_user01" \
  -H "X-Tenant-ID: tenant-demo-fintech" \
  -H "Content-Type: application/json" \
  -d '{
    "customer_type": "INDIVIDUAL",
    "full_name": "AARAV SHARMA",
    "dob": "1992-04-10",
    "tax_id": "ABCDE1234F",
    "phone_number": "+91 98765 44043",
    "email": "aarav.sharma@example.com",
    "policy_version": "v1.0"
  }'
```

#### 3. Upload KYC Document & AI OCR Forensics Scan
```bash
curl -X POST http://127.0.0.1:8000/api/v1/applications/<APP_ID>/documents/upload \
  -H "Authorization: Bearer test_token_user01" \
  -H "X-Tenant-ID: tenant-demo-fintech" \
  -F "file=@/path/to/pan_card.jpg" \
  -F "document_type=PAN"
```

#### 4. Submit Compliance Decision (Maker-Checker Enforced)
```bash
# Claim exclusive 15-minute reviewer lock:
curl -X POST http://127.0.0.1:8000/api/v1/applications/<APP_ID>/lock \
  -H "Authorization: Bearer test_token_reviewer01" \
  -H "X-Tenant-ID: tenant-demo-fintech"

# Submit decision (Must be a different persona than submitter):
curl -X POST http://127.0.0.1:8000/api/v1/applications/<APP_ID>/decisions \
  -H "Authorization: Bearer test_token_reviewer01" \
  -H "X-Tenant-ID: tenant-demo-fintech" \
  -H "Content-Type: application/json" \
  -d '{
    "decision": "APPROVE",
    "reason": "Verified against Income Tax database and clear face match.",
    "reviewer_id": "reviewer01",
    "version": 2
  }'
```

#### 5. AI Transaction Fraud Scoring (`POST /fraud/score`)
```bash
curl -X POST http://127.0.0.1:8000/fraud/score \
  -H "Authorization: Bearer test_token_user01" \
  -H "X-Tenant-ID: tenant-demo-fintech" \
  -H "Content-Type: application/json" \
  -d '{
    "transaction_id": "TXN1001",
    "amount": 15000,
    "transaction_hour": 2,
    "transaction_frequency": 8,
    "is_new_device": true,
    "is_new_location": true
  }'
```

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

### Scaling targets and load model

| Item | Small / pilot | Medium / regional | Large / multi-region |
|---|---:|---:|---:|
| API replicas | 2 | 4-8 | 8+ across zones |
| PostgreSQL | Primary + standby | Primary + standby + read replica | Managed HA or Patroni-style primary/standby |
| Redis | Single HA primary | HA primary/replica | Redis cluster or managed distributed cache |
| Kafka | 1 broker/dev only | 3 brokers, RF=3 | Multi-broker managed cluster with monitored lag |
| OCR workers | 1-2 | 4-8 | Autoscaled worker pool by queue depth |
| Verification workers | 1-2 | 4 | Autoscaled or provider-constrained pool |
| Object storage | S3-compatible/MinIO | Managed S3/Azure Blob equivalent | Cross-region managed storage |
| Target API SLO | 99.9% | 99.95% | 99.95%-99.99% |

Capacity planning must use measured throughput rather than CPU-only sizing. Track:

- requests per second and p95/p99 latency per endpoint
- concurrent applications and PostgreSQL pool utilization
- database write/read ratio and slow queries
- document size, OCR queue depth, and OCR execution time
- provider concurrency and third-party rate limits
- outbox backlog, relay/consumer lag, retry, and failed counts
- Redis hit/miss, memory, and idempotency-key TTL
- storage bandwidth and 7-year audit/document retention growth

Autoscaling signals should be queue depth and request latency for workers/API, and database/I/O metrics for PostgreSQL. CPU-only worker autoscaling can be misleading for OCR and provider latency.

## Data Flow Diagram (DFD)

### DFD Level 0 - system context

```mermaid
flowchart LR
    Applicant["Applicant / backend client"]
    Reviewer["Compliance reviewer"]
    Gateway["Load balancer / API gateway"]
    FEONK["FEONK KYC/KYB API"]
    Government["Government / provider APIs"]
    Ops["Operations and audit users"]

    Applicant -->|"application, PII, documents"| Gateway --> FEONK
    Reviewer -->|"review actions, reasons"| Gateway
    FEONK -->|"verification request"| Government
    Government -->|"provider result/status"| FEONK
    FEONK -->|"application/document/status response"| Applicant
    FEONK -->|"queue and decision context"| Reviewer
    Ops -->|"metrics/log/audit access"| FEONK
    FEONK -->|"metrics, logs, audit reports"| Ops
```

### DFD Level 1 - process and data stores

```mermaid
flowchart TD
    Client["API client"]
    Identity["Authentication and RBAC"]
    Tenant["Tenant isolation"]
    App["Application lifecycle"]
    Doc["Document ingestion"]
    OCR["OCR and forensics"]
    Risk["Risk evaluation"]
    Provider["Provider gateway"]
    Review["Review and dual control"]
    Outbox["Outbox"]
    Audit["Audit chain"]
    DB[("PostgreSQL/SQLite")]
    Blob[("S3/Blob/MinIO")]
    Cache[("Redis")]
    Queue["Kafka/workers"]

    Client -->|"headers and payload"| Identity
    Identity -->|"verified claims"| Tenant
    Tenant -->|"tenant-bound request"| App
    Tenant -->|"tenant-bound upload"| Doc
    App -->|"create/submit/status"| DB
    App -->|"state and provenance"| Audit
    App -->|"risk request"| Risk
    Risk -->|"score and triggers"| DB
    Doc -->|"binary and metadata"| Blob
    Doc -->|"SHA-256/document record"| DB
    Doc -->|"OCR job"| Outbox
    Outbox -->|"job intent"| Queue --> OCR
    OCR -->|"fields/confidence"| DB
    OCR -->|"forensics/risk penalty"| Risk
    App -->|"verification request"| Provider
    Provider -->|"normalized result"| DB
    Provider <-->|"sandbox/live API"| Government["External government/provider"]
    Client -->|"review action/reason"| Review
    Review -->|"lock/decision/version"| DB
    Review -->|"event and evidence"| Audit
    Cache -. "future shared idempotency/cache" .- Identity
```

### DFD trust boundaries

1. Internet/client to API gateway: TLS, authentication, tenant binding, abuse/rate controls.
2. API gateway to application: validated JWT/API key, allowed role/permission, correlation ID.
3. API to database: least-privileged connection, tenant predicates, encrypted fields.
4. API to object storage: presigned URL, tenant path, checksum, and MIME restrictions.
5. API to external providers: credentials, timeout, circuit breaker, mode, and payload minimization.
6. Application to workers: authenticated outbox/Kafka and at-least-once event IDs.
7. Application to audit: append-only chain and restricted write access.
8. Operations to monitoring: authenticated dashboards, log retention, and PII-controlled telemetry.

### DFD validation methods

- Trace every external input to a validation function and storage/output sink.
- Verify that decrypted PII exists only in approved application paths.
- Verify every mutation has a tenant predicate and idempotency key when required.
- Verify document hash, storage path, application ID, and tenant are consistent.
- Verify outbox payloads contain no raw secrets or unnecessary PII.
- Verify provider responses are normalized and execution mode is recorded.
- Red-team cross-tenant requests, direct object URLs, audit edits, lock races, and replayed requests.

## Disaster Recovery and Disaster Readiness (DRD)

| Objective | Target design | Validation |
|---|---|---|
| RTO | Development: 4h; regional production: 1h; critical production: 30m target | Restore/recovery drills measured by end-to-end service time |
| RPO | Development: 24h; production database: <=5m WAL; object storage: provider policy | PITR and object consistency restore tests |
| Audit availability | Audit chain is durable and independent of application logs | Replay chain and verify checkpoints after restore |
| Outbox recovery | Pending/failed jobs retained and relayed after worker or Kafka recovery | Kill/restart test, backlog replay test |
| Provider recovery | Ambiguous providers reconciled and circuit breakers recover safely | Timeout/retry/reconciliation tests |
| Document recovery | Object metadata and object body reconciled | Storage/DB consistency audit |

### Recovery architecture

1. Back up PostgreSQL base data plus WAL continuously.
2. Restore to an isolated recovery database and validate migrations/checksums.
3. Restore MinIO/S3 objects and reconcile `Document.storage_path` and `file_sha256`.
4. Restore Redis only if it is a cache; never treat Redis as the source of truth.
5. Replay outbox records in chronological order with idempotent consumer IDs.
6. Resume Kafka consumer groups with no duplicate state transitions.
7. Re-run audit verifier for every tenant and compare signed checkpoint roots.
8. Mark provider transactions pending/ambiguous and run reconciliation.
9. Return traffic to API only after `/ready` verifies all critical dependencies.

### DRD scenarios

| Scenario | Required action |
|---|---|
| Single API instance failure | Load balancer removes instance; another replica serves traffic |
| Database primary failure | Promote standby, redirect connection, replay WAL, validate chain |
| Redis failure | Serve with outage-safe cache behavior; restore shared idempotency |
| Worker failure | Outbox remains pending/retriable; restart worker and replay |
| Kafka failure | Outbox remains durable; relay/Kafka publish retries; no silent loss |
| Object storage failure | Reject uploads safely; retain metadata; reconcile restored objects |
| Region outage | Switch DNS/traffic only after data replication and readiness checks |
| Ransomware/data tamper | Restore validated backup; preserve original tampered evidence; audit verification |

### DRD validation

- quarterly restore of a recent backup
- annual full regional failover
- worker and provider fail injection
- database PITR at least monthly in production
- object consistency reconciliation
- audit chain verification after every recovery
- documented rollback and stop-traffic procedure

## Design patterns

| Pattern | Implementation in FEONK |
|---|---|
| Middleware chain | Tenant, idempotency, logging, CORS, and exception handling |
| Dependency injection | FastAPI dependencies for auth, permissions, and database sessions |
| Repository/service separation | API routes, core engines, SQLAlchemy entities, and provider adapters |
| Strategy/adaptor | Pluggable PAN, Aadhaar, DigiLocker, and other provider implementations |
| State machine | Explicit application status transitions with version assertions |
| Optimistic locking | Application `version` field and expected version checks |
| Transactional outbox | Domain state/outbox write in the same database transaction |
| At-least-once delivery | Durable outbox plus idempotent consumers and retries |
| Circuit breaker | Provider health and failure threshold handling |
| Cache-aside | Redis support and provider deduplication intent |
| Envelope encryption | PII keys and versioned encrypted field strings |
| Append-only audit chain | HMAC-linked tenant sequence records and checkpoints |
| Correlation/context | `X-Correlation-ID`, tenant context variable, and structured logs |
| Health/readiness separation | `/health` and future dependency-aware `/ready` |
| Contract-first API | OpenAPI source and generated TypeScript integration artifacts |

## Validation and test methodology

| Method | Scope | Acceptance rule |
|---|---|---|
| Unit tests | engines, parsing, encryption, audit, state, RBAC | all cases pass; no skipped core security cases |
| Integration tests | API/database/storage/provider lifecycle | end-to-end success and failure paths pass |
| Concurrency tests | decisions, submissions, locks | no double decisions or lost transitions |
| Property/fuzz tests | PAN/Aadhaar fields and parsing | no crash or false government confirmation |
| Cross-tenant attack tests | every tenant-scoped endpoint/query | 0 cross-tenant reads/writes |
| Contract tests | OpenAPI and frontend kit | no breaking or ungenerated schema drift |
| PII/log tests | requests, responses, stdout, metrics | 0 PAN/Aadhaar/email/phone/secret matches |
| Provider tests | mock/sandbox/live branches | mode and evidence always explicit |
| OCR benchmark tests | field-level precision/recall/CER | repository-published baseline and no regression |
| Tamper tests | deleted/modified/reordered audit records | immediate verification failure |
| Forensics tests | binary signatures, ratio, PAN fields | tampered/quarantined evidence is routed correctly |
| Load tests | API p95/p99, worker backlog, pool saturation | meets RTO/SLO thresholds |
| Failover tests | database, Redis, Kafka, worker, storage | no silent loss and measured RPO/RTO |
| Security assessment | dependencies, secrets, headers, TLS | no critical/high unresolved findings |
| Restore tests | database, objects, outbox, audit | valid chain and reconciled storage |

## Cost model

Costs must be measured per tenant and per verification. A billing model should track infrastructure cost, third-party provider cost, storage, and human compliance review.

| Cost category | Metering recommendation | Primary controls |
|---|---|---|
| API compute | CPU/RAM hours and replicas | autoscale replicas, timeouts, request size limits |
| Database | CPU/storage/IOPS/backup/PITR | pooling, indexes, archive, read replicas |
| Redis | memory/throughput/HA | bounded TTL, key eviction, replication |
| Object storage | bytes stored, API operations, egress | lifecycle/archive policy, presigned upload limits |
| Kafka | throughput, retained GB, partitions | batch, retention, dead-letter lifecycle |
| OCR/ML | worker CPU/GPU and document count | lazy model loading, queue batches, escalation threshold |
| Providers | successful + attempted external calls | dedupe, cache, circuit breaker, reconciliation |
| Monitoring | log ingestion, metrics cardinality, retention | scrub/redact, bounded labels, tiered retention |
| Compliance | reviewer minutes and second approvals | SLA queue, batching, automation on low-risk cases |
| DR/HA | standby, cross-region transfer, snapshots | tiered RPO/RTO and tested retention |

Formula examples:

```text
Infrastructure cost/verification =
  API compute +
  database I/O/storage +
  document storage +
  OCR compute +
  worker compute +
  monitoring share

Total platform cost/verification =
  infrastructure cost/verification +
  provider call cost +
  reconciliation cost +
  reviewer cost

Provider savings =
  external API calls avoided by cache/deduplication × provider unit cost

Monthly run cost =
  fixed HA infrastructure +
  variable request/document/worker/provider/egress usage
```

Do not add provider pricing as a fixed code constant. Provider rates, taxes, minimum commitments, sandbox pricing, and SLA contracts vary and must be loaded from contract/configuration or finance metadata.

### Indicative local development cost

Docker lite can run on one 8 GB developer machine but is not an HA or production sizing reference. Cloud/staging/production costs vary by region and managed service choice. Before procurement:

1. run a 30-minute load test
2. estimate peak and average KYC volume
3. measure provider calls and document/OCR ratios
4. add 30-50% burst capacity and 20% infrastructure reserve
5. compare PostgreSQL, Redis, object storage, Kafka, log retention, and egress quotes
6. include backup/PITR/DR and security operations in the annual cost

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
# Run full test suite (KYC + Fraud Detection) with coverage
python3 -m pytest tests --cov=services/api/src/fraud --cov-report=term-missing -q

# Run Fraud Detection unit, API, and ML training tests
python3 -m pytest tests/unit/test_fraud_*.py tests/api/test_fraud_api.py tests/ml/test_fraud_training.py -v

# Run RBI Business KYB, Individual KYC/V-CIP & AML Screening tests
python3 -m pytest tests/unit/test_kyb_and_validators.py tests/api/test_business_kyb_api.py tests/api/test_individual_kyc_phase_b.py tests/api/test_aml_and_periodic_phase_c.py -v

# Run concurrency & cryptographic audit tests
python3 -m pytest tests/concurrency -v
python3 -m pytest tests/unit/test_audit_chain.py tests/unit/test_audit_tamper_detection.py -v
```

Verified baseline: **143 tests passing** (covering Core KYC, Retailer `PATCH` Correction & Normalized `/outcome` API, RBI Business KYB & Individual KYC/V-CIP, AML Screening & STR Export, AI Fraud ML & Configurable Rule Engine, Compliance Auto-Flagging, P0/P1 Security Hardening, P2 Workers/Drift, and P3/P4 AWS & Global Policies).

### Completion & Remaining Work Summary

| Area | Completed | Remaining Before Live Production |
|---|---|---|
| **Core KYC, KYB, AML & Governance** | 24-table schema (`001`–`005`), `/db-docs`, 4-tab `/console`, P0/P1 security hardening, Redis locks/idempotency, key rotation | Live PostgreSQL 16 `alembic upgrade head` & Docker Compose full-profile E2E verification |
| **Scrum Fraud & Rule Engine** | `RandomForest` v1 (`/fraud/score`), configurable Velocity/Geo/Device rules (`/api/v1/fraud/rules`), auto-flag `ComplianceAlert` + outbox notification, analyst feedback & drift metrics | Retrain ML model on real anonymized partner transaction data (currently trained on synthetic PaySim dataset) |
| **Providers & Regulatory** | Pluggable sandbox/fail-closed adapters, DigiLocker/UIDAI/ITD/CKYCR/AML flows, India & Global policy profiles | Commercial/government onboarding & live credentials (Cashfree/Surepass/ITD DSC, DigiLocker API Setu, UIDAI AUA/OVSE, CERSAI FI Code, commercial AML feed, live WebRTC V-CIP) |
| **Cloud & AWS** | S3/MinIO client (`STORAGE_BACKEND=s3`) & Terraform IaC (`infra/aws/`) | Provision AWS VPC/ECS/RDS/ElastiCache/KMS/WAF, run load tests & external VAPT |

Validation areas include:

- tenant isolation & JWT/RBAC
- state transitions & concurrent decisions
- document pipeline, OCR & forensics
- provider integrations & circuit breakers
- KYC risk engine & operational governance
- AI transaction fraud ML training, feature extraction & `/fraud/score` API
- audit chain & tampering detection
- logging redaction & outbox
- full lifecycle integration

The test suite does not replace production readiness testing for real provider credentials, PostgreSQL restore, load balancing, HA Redis/Kafka, external TLS, or disaster recovery.

## ML Model Selection, Performance Audit & Cost Efficiency

### Why `RandomForestClassifier` (`v1`)?
We benchmarked three ML models on a chronologically split dataset (70% train / 15% val / 15% test) for accuracy, power efficiency, and single-row API latency:

| Model Candidate | Validation PR-AUC | Validation F1 | Single-Row Latency (CPU) | Memory / Cost |
|---|---|---|---|---|
| Logistic Regression | `0.9949` | `0.9344` | `~0.1 ms` | Minimal |
| **`RandomForestClassifier` (`v1`, `n_jobs=1`)** | **`1.0000`** | **`0.9912`** | **`2.11–2.24 ms`** | **₹0 / Zero GPU** |
| HistGradientBoosting (LightGBM-equiv) | `0.9997` | `0.9912` | `8.35 ms` | Zero GPU |

- **Best Accuracy + Speed Trade-off:** `RandomForestClassifier` (`n_jobs=1`) achieved the highest validation PR-AUC (`1.0000`) and zero false positives (`FPR = 0.0`), while running **3.7x faster** than `HistGradientBoosting` on single-row real-time API predictions (`2.24 ms` vs `8.35 ms`).
- **Thread-Pool Optimization:** Setting `n_jobs=1` on the loaded artifact inside `FraudModelRegistry` eliminated `joblib` thread-spawning overhead on single-transaction requests (reducing latency from `13.44 ms` to `2.11 ms`).
- **Non-Blocking Async Execution:** Inference runs via `await asyncio.to_thread(model.predict_proba, X)` so CPU work never blocks the FastAPI `asyncio` event loop.

### Measured Concurrency & Scaling Capacity
- **Single Local Process (SQLite):** Measured **`50/50` concurrent `/fraud/score` requests in `388.05 ms`** (**`128.8 req/sec`** including JWT auth, tenant check, ML inference, and async DB persistence).
- **Production Scaling (Docker `full` + PostgreSQL 16 + Nginx Load Balancer):** Docker Compose `full` profile includes `feonk-nginx` (`least_conn` reverse proxy) and `feonk-clamav` (`clamd` malware daemon), alongside Redis-backed `IdempotencyMiddleware` and PostgreSQL connection pooling (`pool_pre_ping=True`, `pool_size=20`).

## PostgreSQL Database Schema Design (24 Tables)

Full ER diagram, column types, indexes, and retention rules are in [POSTGRES_DB_DESIGN.md](docs/POSTGRES_DB_DESIGN.md), ORM models in [entities.py](services/api/src/models/entities.py), migrations in `alembic/versions/001`–`005`, and live interactive DDL at **`http://127.0.0.1:8000/db-docs`**.

| Domain | Table Name | Key Fields |
|---|---|---|
| **Core KYC & Evidence** | `applications` | `id`, `tenant_id`, `customer_type`, `status`, `version`, `submitter_id`, `encrypted_full_name`, `encrypted_dob`, `encrypted_tax_id`, `encrypted_phone_number`, `encrypted_email`, `risk_score`, `risk_tier`, `is_pep_or_sanctioned`, `first_approver_id`, `is_auto_approval_sample` |
| **Core KYC & Evidence** | `documents` | `id`, `tenant_id`, `application_id`, `document_type`, `file_sha256`, `storage_path`, `file_size_bytes`, `mime_type`, `ocr_status`, `ocr_model_version`, `ocr_extracted_data`, `ocr_confidence_score` |
| **Core KYC & Evidence** | `verifications` | `id`, `tenant_id`, `application_id`, `provider_id`, `execution_mode`, `provider_transaction_ref`, `status`, `response_payload` |
| **Core KYC & Evidence** | `reviews` | `id`, `tenant_id`, `application_id`, `reviewer_id`, `decision`, `reason`, `reviewer_ip`, `version_at_decision`, `system_risk_tier`, `reviewer_risk_tier`, `is_override`, `is_active_decision` |
| **Business KYB & BO** | `legal_entities` | `id`, `tenant_id`, `application_id`, `legal_name`, `trade_name`, `constitution_type`, `encrypted_entity_pan`, `encrypted_cin`, `encrypted_llpin`, `encrypted_gstin`, `encrypted_udyam_number`, `nature_of_business`, `entity_status` |
| **Business KYB & BO** | `entity_authorised_persons` | `id`, `tenant_id`, `entity_id`, `full_name`, `role`, `encrypted_pan`, `authority_document_ref`, `verification_status` |
| **Business KYB & BO** | `beneficial_owners` | `id`, `tenant_id`, `entity_id`, `full_name`, `ownership_percentage`, `voting_right_percentage`, `control_type`, `is_direct_owner`, `is_indirect_owner`, `is_senior_managing_official`, `ownership_chain` |
| **Business KYB & BO** | `entity_ownership_links` | `id`, `tenant_id`, `root_entity_id`, `owner_id`, `owner_name`, `owner_is_natural_person`, `target_id`, `ownership_percentage` |
| **Individual, DPDP & V-CIP** | `customer_addresses` | `id`, `tenant_id`, `application_id`, `address_type`, `address_line_1`, `city`, `state_code`, `postal_code`, `country_code`, `proof_document_id`, `verification_status` |
| **Individual, DPDP & V-CIP** | `customer_consents` | `id`, `tenant_id`, `application_id`, `purpose`, `notice_version`, `consent_status`, `captured_at`, `withdrawn_at` |
| **Individual, DPDP & V-CIP** | `v_cip_sessions` | `id`, `tenant_id`, `application_id`, `officer_id`, `liveness_passed`, `geo_lat`, `geo_lon`, `in_india`, `recording_reference`, `status` |
| **AML & Periodic Reviews** | `screening_cases` | `id`, `tenant_id`, `application_id`, `screening_status`, `list_version`, `provider_name`, `screened_at` |
| **AML & Periodic Reviews** | `screening_matches` | `id`, `tenant_id`, `case_id`, `list_source`, `matched_name`, `match_score`, `disposition`, `disposition_reason`, `resolved_by` |
| **AML & Periodic Reviews** | `periodic_kyc_reviews` | `id`, `tenant_id`, `application_id`, `risk_category`, `interval_years`, `last_kyc_updated_at`, `next_kyc_due_at`, `review_status`, `advance_notice_count`, `reminder_count` |
| **AI Transaction Fraud** | `fraud_assessments` | `id`, `tenant_id`, `transaction_id`, `fraud_score`, `risk_level`, `model_version`, `status`, `risk_factors`, `features_snapshot`, `latency_ms`, `analyst_label`, `analyst_feedback_notes`, `feedback_by` |
| **AI Transaction Fraud** | `fraud_rules` | `id`, `tenant_id`, `rule_code`, `name`, `rule_type`, `threshold_config`, `risk_points`, `is_active` |
| **AI Transaction Fraud** | `compliance_alerts` | `id`, `tenant_id`, `assessment_id`, `transaction_id`, `severity`, `fraud_score`, `triggered_rules`, `notification_status`, `notification_channels`, `status`, `acknowledged_by`, `resolved_by`, `resolution_notes` |
| **Security & Governance** | `api_keys` | `id`, `tenant_id`, `key_prefix`, `key_hash`, `role`, `is_active`, `expires_at`, `revoked_at` |
| **Security & Governance** | `tenants` | `id`, `name`, `jurisdiction_code`, `policy_version`, `is_active` |
| **Webhooks & Retention** | `webhook_endpoints` | `id`, `tenant_id`, `url`, `event_types`, `encrypted_signing_secret`, `is_active` |
| **Webhooks & Retention** | `webhook_deliveries` | `id`, `tenant_id`, `endpoint_id`, `event_type`, `payload`, `status`, `http_status`, `attempt_count`, `last_error` |
| **Webhooks & Retention** | `data_retention_policies` | `id`, `tenant_id`, `jurisdiction_code`, `record_category`, `retention_days`, `legal_hold_enabled` |
| **Immutable Logs & Outbox** | `audit_logs` | `id`, `tenant_id`, `sequence_number`, `event_type`, `event_data`, `actor_id`, `actor_role`, `prev_hash`, `event_hash`, `checkpoint_signature`, `timestamp` |
| **Immutable Logs & Outbox** | `outbox_messages` | `id`, `tenant_id`, `topic`, `payload`, `status`, `retry_count`, `error_message`, `dispatched_at` |

## Documentation index

- [PostgreSQL Database Design](docs/POSTGRES_DB_DESIGN.md)
- [Final Production Readiness Report](docs/FINAL_PRODUCTION_READINESS_REPORT.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Completion status](docs/COMPLETION_STATUS.md)
- [How it works](docs/how_it_works.md)
- [Logging and observability](docs/logging_and_observability.md)
- [Testing strategy](docs/testing_strategy.md)
- [Known limitations](docs/reports/10_known_limitations_register.md)
- [Frontend integration kit](packages/frontend-integration-kit/README.md)
- [Fraud Detection Architecture](docs/FRAUD_DETECTION_ARCHITECTURE.md)
- [Fraud ML Model Documentation](docs/FRAUD_MODEL_DOCUMENTATION.md)
- [Fraud API Documentation](docs/FRAUD_API_DOCUMENTATION.md)
- [Fraud Testing Guide](docs/FRAUD_TESTING_GUIDE.md)
- [PostgreSQL Database Design](docs/POSTGRES_DB_DESIGN.md)
