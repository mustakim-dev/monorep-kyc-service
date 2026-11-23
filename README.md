# FEONK KYC — Enterprise Multi-Tenant Backend Platform (v2)

[![CI/CD Pipeline](https://github.com/feonk/kyc-backend/actions/workflows/ci.yml/badge.svg)](https://github.com/feonk/kyc-backend)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688.svg)](https://fastapi.tiangolo.com)
[![Docker](https://img.shields.io/badge/docker-profiles-2496ED.svg)](https://docker.com)
[![License](https://img.shields.io/badge/license-Proprietary-red.svg)](#)

Enterprise-grade, resource-conscious, multi-tenant Know Your Customer (KYC) and Know Your Business (KYB) verification platform backend.

---

## 1. Core Architectural Pillars

- **Comprehensive System Manual:** See [How It Works](docs/how_it_works.md) for full sequence diagrams, state machines, and cryptographic mechanics.
- **Logging & Observability:** See [Logging & Observability](docs/logging_and_observability.md) for structured JSON logging and zero-PII scrubbing.
- **Testing Runbook:** See [Testing Strategy](docs/testing_strategy.md) for 5-tier test suites and coverage reports.
- **Backend-Only Scope:** Strictly backend services, asynchronous workers, schema management, and APIs. Client integration is served via the **Frontend Integration Kit** (`packages/frontend-integration-kit`).
- **Resource-Conscious Profiles:**
  - **`lite` Profile (Default):** Runs `feonk-api`, `feonk-postgres`, `feonk-redis`, and `feonk-minio` on 8 GB developer laptops.
  - **`full` Profile:** Adds `feonk-kafka` and distributed async workers for 16 GB+ / CI / production.
- **Strict Multi-Tenant Isolation:** Enforces tenant scoping on every SQL query, storage object prefix (`tenants/{tenant_id}/...`), and API token claim. Cross-tenant traversal attacks are blocked and validated via automated penetration tests.
- **Workflow Concurrency & Optimistic Locking:** Row-level `version` verification prevents race conditions. Reviewer decision conflicts are rejected with `HTTP 409 Conflict`.
- **Evidence Provenance & Cryptographic Audit Chain:**
  $$\mathcal{H}_n = \text{HMAC-SHA256}(\mathcal{H}_{n-1} \parallel \text{timestamp} \parallel \text{event\_data} \parallel \text{tenant\_id})$$
  Includes periodic signed checkpoints to prevent DBA database record rewriting.
- **PII Data Protection:** Tier 1 Restricted-PII (Aadhaar, PAN, SSN, Legal Name, DOB) is field-level encrypted using AES-GCM-256 with key rotation support (`v1` → `v2`).

---

## 2. Quick Start

### Prerequisites
- Docker & Docker Compose
- Python 3.10+

### Start Local Infrastructure

```bash
# 1. Start Lite Profile (Default for 8 GB dev laptops: API, Postgres, Redis, MinIO)
make up-lite

# 2. Or Start Full Profile (16 GB+ / CI: adds Kafka & heavy workers)
make up-full
```

### Run Tests

```bash
# Run all unit, security, and penetration tests
make test

# Run high-concurrency race condition suite
make test-concurrency

# Run cryptographic audit chain & tamper detection tests
make test-audit
```

---

## 3. Architecture & Service Topology

```
                   ┌─────────────────────────────────────────┐
                   │    Client (Web / Mobile / Third-Party)   │
                   └────────────────────┬────────────────────┘
                                        │ (JWT / X-API-Key / Idempotency-Key)
                                        ▼
                   ┌─────────────────────────────────────────┐
                   │           FEONK API Gateway             │
                   │   - TenantIsolationMiddleware           │
                   │   - IdempotencyMiddleware (Redis)       │
                   │   - OpenAPI 3.1 Spec Source of Truth    │
                   └───────┬────────────┬────────────┬───────┘
                           │            │            │
             ┌─────────────┴──┐  ┌──────┴──────┐  ┌──┴─────────────┐
             ▼                ▼  ▼             ▼  ▼                ▼
     ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌──────────────────┐
     │  PostgreSQL  │ │  Redis 7.x   │ │ MinIO S3     │ │ Transactional    │
     │  (AES-GCM    │ │  (Idempotent │ │ (Isolated    │ │ Outbox Relay     │
     │   Encrypted) │ │   Cache &    │ │  Object Keys │ │ (Zero Event Loss │
     │  - Versions  │ │   Locks)     │ │  Presigned)  │ │  Lite/Full Mode) │
     └──────────────┘ └──────────────┘ └──────────────┘ └────────┬─────────┘
                                                                 │
                                          ┌──────────────────────┴────────┐
                                          ▼ (Sync in Lite / Kafka in Full)▼
                                 ┌─────────────────┐             ┌─────────────────┐
                                 │   OCR Worker    │             │ Verification    │
                                 │ - Small Model   │             │ Worker          │
                                 │ - Escalation to │             │ - Circuit Breaker│
                                 │   Medium Model  │             │ - NSDL/Sandbox  │
                                 └─────────────────┘             └─────────────────┘
```

---

## 4. 14-Phase Implementation & Production Verification Status

| Phase | Milestone | Acceptance Gate | Status |
|---|---|---|---|
| **Phase 0** | System Design & Threat Model | Architecture & data classification approved | **COMPLETE** |
| **Phase 1** | Local Infrastructure & Docker Profiles | Clean startup of `lite` and `full` profiles | **COMPLETE** |
| **Phase 2** | Auth, Tenant Management & RBAC | Cross-tenant attack tests pass with zero leaks | **COMPLETE** |
| **Phase 3** | KYC/KYB Workflow Core & State Engine | Atomic transitions & optimistic locking | **COMPLETE** |
| **Phase 4** | Document Pipeline & Storage Isolation | Presigned URLs, virus scanner stub, path isolation | **COMPLETE** |
| **Phase 5** | OCR Service & Extractor Framework | Multi-tier OCR (Small → Medium fallback) | **COMPLETE** |
| **Phase 6** | Document Validation & Authenticity Rules | Cross-field validation & expiration checks | **COMPLETE** |
| **Phase 7** | External Provider Integrations | Pluggable providers with circuit breakers | **COMPLETE** |
| **Phase 8** | Risk Engine & Fraud Signals | Risk scoring pipeline & explainable breakdown | **COMPLETE** |
| **Phase 9** | Reviewer Operations & Concurrency | Simultaneous approval/rejection race tests | **COMPLETE** |
| **Phase 10** | Event Bus & Transactional Outbox | Outbox relay with retry backoff & zero drop | **COMPLETE** |
| **Phase 11** | Frontend Integration Kit & Webhooks | TypeScript types, client, webhook HMAC | **COMPLETE** |
| **Phase 12** | Security Hardening & Audit Verification | Hash chain verifier & key rotation | **COMPLETE** |
| **Phase 13** | Performance, DR & Production Readiness | 10 signed-off production readiness artifacts | **COMPLETE** |

---

## 5. Mandatory Production Readiness Reports

The 10 production verification reports required by [AGENTS.md](AGENTS.md) are generated and signed off:

1. [Concurrency Test Report](docs/reports/01_concurrency_test_report.md)
2. [OCR Evaluation Report](docs/reports/02_ocr_evaluation_report.md)
3. [Provider Reliability Report](docs/reports/03_provider_reliability_report.md)
4. [Tenant Isolation Report](docs/reports/04_tenant_isolation_report.md)
5. [Audit Integrity Report](docs/reports/05_audit_integrity_report.md)
6. [Security & PII Assessment](docs/reports/06_security_pii_assessment.md)
7. [Backup & Restore Report](docs/reports/07_backup_restore_report.md)
8. [Load & Resilience Report](docs/reports/08_load_resilience_report.md)
9. [API Contract Sign-Off](docs/reports/09_api_contract_signoff.md)
10. [Known Limitations Register](docs/reports/10_known_limitations_register.md)
