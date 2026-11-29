# FEONK KYC/KYB Backend Architecture

## 1. Purpose

This document describes the implemented backend architecture, runtime boundaries, data flows, scaling model, failure behavior, and integration contract.

The FastAPI application is the system's integration boundary. PostgreSQL/SQLite stores durable state, S3-compatible storage holds documents, Redis is configured for cache support, Kafka is the full-profile event bus, and outbox records provide durable asynchronous intent.

## 2. Logical architecture

```mermaid
flowchart TD
    C["Client / SDK / API Gateway"]
    LB["Load Balancer (deployment-specific)"]

    subgraph API["FastAPI API tier"]
        MW["Tenant, idempotency, logging, CORS"]
        APP["Application service"]
        DOC["Document and forensics service"]
        OCR["OCR service"]
        REV["Review and governance service"]
        PROV["Provider abstraction"]
        RISK["Risk engine"]
        AUD["Audit service"]
    end

    subgraph STORAGE["Storage and persistence"]
        SQL[("PostgreSQL / SQLite")]
        OBJ[("S3 / MinIO")]
        CACHE[("Redis")]
        OUT[("Outbox")]
        LOGDB[("Audit hash chain")]
    end

    subgraph WORK["Workers"]
        OCRW["OCR worker"]
        AUDW["Audit worker"]
        RELAY["Outbox relay"]
    end

    subgraph BUS["Event and monitoring"]
        KF["Kafka"]
        PROM["Prometheus"]
        LOKI["Loki"]
        GRAF["Grafana"]
        KUI["Kafka UI"]
    end

    C --> LB --> MW
    MW --> APP
    MW --> DOC
    MW --> REV
    MW --> OCR
    APP --> RISK --> PROV
    APP --> SQL
    DOC --> OBJ
    DOC --> SQL
    REV --> SQL
    OCR --> SQL
    APP --> AUD --> LOGDB
    APP --> OUT
    CACHE -. current deployment support; idempotency migration pending .-> MW
    OUT -. lite .-> RELAY
    OUT -. full .-> KF --> RELAY
    RELAY --> OCRW --> SQL
    AUDW --> LOGDB
    MW --> PROM
    MW --> LOKI
    PROM --> GRAF
    LOKI --> GRAF
    KF --> KUI
```

## 3. Request lifecycle

1. The ingress/load balancer terminates TLS and forwards to a FastAPI replica.
2. CORS and request middleware process the request.
3. Logging middleware creates or propagates `X-Correlation-ID`, records path/status/latency, and returns the correlation header.
4. Tenant middleware requires `X-Tenant-ID` for protected routes and sets a context variable for the request.
5. Authentication dependencies verify JWT or API key and compare the credential tenant with the header tenant.
6. Idempotency middleware optionally caches successful mutation responses by tenant and `Idempotency-Key`.
7. Route dependencies open SQLAlchemy sessions and enforce permissions.
8. Service logic performs tenant-filtered reads/writes and optimistic state checks in transactions.
9. Audit and outbox records are persisted as domain evidence.
10. The response is logged and exported through Prometheus metrics.

## 4. Data model

| Entity | Responsibility |
|---|---|
| Application | Customer type, status, version, encrypted PII, risk, submitter, and four-eyes fields |
| Document | Tenant, application, storage path, SHA-256, MIME, OCR status, OCR data, and provenance |
| Verification | Provider, execution mode, transaction reference, status, and provider payload |
| Review | Reviewer, action, reason, version, IP, override, and active decision |
| AuditLog | Tenant sequence, event, actor, HMAC chain, timestamp, and checkpoint signature |
| OutboxMessage | Topic, JSON payload, dispatch status, retry count, and dispatch metadata |

Mutable workflow entities use `version`. Audit sequence numbers are unique per tenant.

## 5. Tenant isolation

Each tenant is identified from `X-Tenant-ID` and credential claims. Protected route operations must filter application/document/verification/review data by tenant.

Storage objects use tenant-specific paths:

```text
tenants/<tenant-id>/applications/<application-id>/documents/<document-id>/<filename>
```

Current limitations:

- Tenant middleware accepts a header before credential authentication on public routes.
- API routes and tests, not SQL row-security policies, enforce isolation.
- PostgreSQL schemas or RLS are not yet the primary database isolation boundary.
- Tenant-level storage bucket or quota enforcement is not a substitute for a tenant-aware object ACL.

## 6. State transitions

The main workflow is:

```mermaid
stateDiagram-v2
    [*] --> DRAFT
    DRAFT --> SUBMITTED
    SUBMITTED --> IN_REVIEW
    IN_REVIEW --> PENDING_SECOND_APPROVAL
    IN_REVIEW --> SENIOR_REVIEW
    IN_REVIEW --> REQUIRES_INFO
    IN_REVIEW --> APPROVED
    IN_REVIEW --> REJECTED
    IN_REVIEW --> ESCALATED
    PENDING_SECOND_APPROVAL --> APPROVED
    PENDING_SECOND_APPROVAL --> REJECTED
    PENDING_SECOND_APPROVAL --> ESCALATED
    SENIOR_REVIEW --> APPROVED
    SENIOR_REVIEW --> REJECTED
    SENIOR_REVIEW --> ESCALATED
    REQUIRES_INFO --> SUBMITTED
```

The exact terminal and allowed transitions are enforced in `core/state_engine.py`. Concurrent updates must be guarded by transaction/optimistic version checks.

## 7. Document, OCR, and verification flow

```mermaid
sequenceDiagram
    participant C as Client
    participant A as API
    participant S as Storage
    participant D as Database
    participant O as OCR
    participant P as Provider

    C->>A: Upload document
    A->>A: MIME/size/virus/forensics checks
    A->>S: Store document
    A->>D: Persist SHA-256 and provenance
    A->>D: Create pending OCR outbox
    C->>A: Trigger verification
    A->>D: Verify document exists and is not quarantined
    A->>O: OCR extraction
    O->>D: Persist result and status
    A->>P: Standardized verification request
    P-->>A: Mode, status, transaction reference
    A->>D: Persist verification evidence
    A->>D: Apply validation/risk policy
    A->>D: Return result
```

The verification endpoint must not report success as completed when only a pending worker intent exists.

## 8. Provider model

Providers implement a standardized response containing:

- provider ID
- execution mode: `mock`, `sandbox`, or `live`
- provider transaction reference
- status
- normalized response fields

Live provider behavior depends on credentials and gateway configuration. Sandbox/mock paths must remain deterministic and must not be represented as government-confirmed live results.

## 9. Audit architecture

Audit entries use:

```text
Hn = HMAC-SHA256(H(n-1) || timestamp || event_data || tenant_id)
```

Properties:

- tenant-specific sequence number
- unique tenant/sequence constraint
- verification tool for altered, deleted, or reordered records
- periodic checkpoint field
- document, OCR, provider, risk, reviewer, and timestamp evidence

The checkpoint mechanism should use an asymmetric or KMS-backed signing key in production. An HMAC-only implementation can detect local tampering but does not protect against an actor who controls the HMAC key.

## 10. Outbox and worker behavior

Domain state and outbox intent are committed together.

| Mode | Behavior |
|---|---|
| `sync_dev` | Registered handlers or local relay process pending outbox work |
| `lite` | Pending jobs remain visible; workers or relay must process them |
| `async_kafka` | Full-profile relay publishes to Kafka and marks dispatch state |

The outbox relay retries failures and marks exhausted messages `failed`. Kafka publishing, consumer group ownership, and dead-letter routing must be verified in production before deployment.

## 11. Load balancing and horizontal scaling

The HTTP application has no session affinity requirement. Scale API replicas behind a Layer 7 load balancer.

```text
LB health route: /health (initial liveness)
LB readiness route: /ready (production implementation required)
LB metrics route: /metrics
```

Production requirements:

1. Add `/ready` to verify database, Redis, storage, and configured provider essentials.
2. Configure separate liveness and readiness checks.
3. Shared idempotency must use Redis or the database.
4. Use PostgreSQL connection limits appropriate to replica count.
5. Put worker processes behind Kafka consumer groups.
6. Use at least two API replicas.
7. Do not scale the audit verifier unsafely; use leader/locking semantics if more than one audit worker is active.
8. Configure timeouts for all HTTP, database, storage, and provider calls.

## 12. Observability

### Metrics

`/metrics` exports request totals, request duration totals/counts, application status counters, reviewer action counters, provider verification counters, outbox counters, and queue gauges.

These in-process counters are process-local. Prometheus aggregation across replicas is still valid for counters and gauges if each replica is scraped, but an operational dashboard must label or aggregate by instance.

### Logs

Logging middleware emits start/completion records with:

- HTTP method
- URL path
- status
- duration
- correlation ID
- tenant ID

The sanitizer redacts PAN, Aadhaar, email, phone, bearer token, password, and secret-key patterns. It is not a substitute for schema-level PII prevention.

### Dashboards

Prometheus, Grafana, Loki, Promtail, and Kafka UI are provisioned for Docker Compose. Grafana and Promtail need production authentication and retention controls.

## 13. Exception policy

| Category | Expected response |
|---|---|
| Input/schema violation | 422 JSON detail |
| Missing tenant context | 400 |
| Missing/expired/invalid credentials | 401 |
| Tenant mismatch, role, or permission denial | 403 |
| Document prerequisite violation | 400 |
| Illegal state transition | 409 or 422, consistent with route implementation |
| State/version conflict | conflict response and no state mutation |
| External provider timeout/failure | normalized provider result plus evidence/status |
| Unexpected server exception | 500 generic detail, no raw exception or stack in body |

Every 5xx should emit a structured error log with correlation ID and exception class. Avoid logging full request bodies, credentials, PII, provider secrets, or decrypted identity fields.

## 14. Security boundaries

- AES-GCM field encryption for classified PII
- HMAC audit chaining
- JWT/API-key authentication
- Tenant credential agreement
- RBAC permission dependencies
- Reviewer separation of duties
- Query and storage tenant isolation
- PII log scrubbing
- Idempotency keys
- Presigned object URLs

Before production, add:

- external identity-provider validation
- database-backed shared idempotency
- dependency-aware readiness
- KMS/HSM key integration
- TLS everywhere
- network policies
- secret rotation
- asymmetric audit checkpoints
- backup and restore automation
- distributed tracing
- alert routing

## 15. Deployment profiles

| Profile | Core services | Intended use |
|---|---|---|
| Local | API + SQLite or external PostgreSQL | Developer testing |
| Lite | API, PostgreSQL, Redis, S3Mock/MinIO | 8 GB development |
| Monitoring | Prometheus, Grafana, Loki, Promtail | Observability |
| Full | Lite plus Kafka/KRaft and workers | CI/staging/production-equivalent |

## 16. Integration contract

Integrators should use:

- `X-Tenant-ID`
- Authorization credentials
- `Idempotency-Key` for mutations
- `X-Correlation-ID` when supported by the client
- OpenAPI 3.1 schemas
- generated TypeScript types and client

Backend clients must never infer government verification success from mock/sandbox execution mode.
