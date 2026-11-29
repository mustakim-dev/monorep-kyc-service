# FEONK KYC — Backend Master Context (v2)
## Autonomous Agent & Developer Implementation Specification

---

## 1. System Overview & Core Principles

FEONK KYC is an enterprise-grade, multi-tenant Know Your Customer (KYC) and Know Your Business (KYB) verification platform backend.

### Primary Directives & Boundary Definitions
1. **Backend-Only Scope:**
   - Strictly backend services, workers, storage, schemas, and APIs.
   - No reviewer frontend or UI development. All UI integration is served via the **Frontend Integration Kit** (OpenAPI specs, mock servers, client SDK types, and contract fixtures).
2. **Docker-First & Resource-Conscious Deployment:**
   - **Lite Profile (Default for dev/8GB machines):** API, PostgreSQL, Redis, MinIO (mock storage). Kafka & heavy OCR models optional.
   - **Full Profile (16GB+ machines / CI / Production):** Adds Kafka, Zookeeper/KRaft, OCR workers, asynchronous verification pipelines.
3. **Multi-Tenant Isolation:**
   - Strict tenant boundary isolation at schema/row and storage level. Cross-tenant access is prohibited and verified via automated attack testing.
4. **Provider Abstraction:**
   - Pluggable external verification providers (e.g., PAN, Aadhaar/DigiLocker, Passport, Corporate Registry) with sandbox, mock, and live modes. Zero business logic coupling to external provider formats.
5. **Context Preservation:**
   - Self-contained architecture, explicit state machines, schema migrations, and documentation allowing seamless context handover across autonomous agent sessions.

---

## 2. Docker Profile Strategy & Lite Mode Reliability

### Container Profiles
- `lite` (Default):
  - Services: `feonk-api`, `feonk-postgres`, `feonk-redis`, `feonk-minio`
  - Targets: 8 GB RAM laptops.
  - OCR Execution: Sequential escalation, lazy loading, single worker thread if run locally; avoids loading heavy models simultaneously.
- `full`:
  - Services: All `lite` services + `feonk-kafka`, `feonk-ocr-worker`, `feonk-verification-worker`, `feonk-audit-worker`.
  - Targets: 16 GB+ RAM machines, CI/CD, and staging/production.

### Lite Mode Architectural Rules
1. **Application & Document Ingestion:**
   - Application creation, document upload, and validation registration must succeed in `lite` mode.
2. **Transactional Outbox Pattern:**
   - All asynchronous job dispatches are persisted to an outbox table within the same atomic database transaction as the domain state update.
3. **Explicit Pending States:**
   - When Kafka or background workers are offline/unavailable, jobs must be clearly recorded as `pending_dispatch` or `queued`.
   - The API must **never** report OCR or verification as completed without worker execution.
4. **In-Process / Synchronous Local Execution Option:**
   - Provide an explicit development mode flag (`FEONK_EXECUTION_MODE=sync_dev`) allowing jobs in the outbox to be processed synchronously or via an in-memory/Redis queue without Kafka.
5. **Zero Silent Event Loss:**
   - System failure to reach Kafka must leave records in `pending_dispatch` for future outbox relay rather than dropping events.

---

## 3. Detailed Engineering Requirements

### A. Concurrency and Workflow Integrity
- **Optimistic Locking:** Enforce version columns (`version INT NOT NULL DEFAULT 1`) on all mutable entities, specifically `applications`, `verifications`, and `reviews`.
- **Atomic State Transitions:** All workflow state changes must execute in explicit database transactions with strict transition assertions (`DRAFT -> SUBMITTED -> IN_REVIEW -> APPROVED / REJECTED / ESCALATED`).
- **Conflict Prevention:** Concurrent reviewer decisions on the same application must be rejected using database-level locking (`SELECT ... FOR UPDATE`) or optimistic version checks.
- **Unique Final Decisions:** A unique constraint on active decisions ensures no application can have conflicting finalized states (e.g., simultaneous approval and rejection).
- **Idempotency:** Enforce idempotency keys (`Idempotency-Key` header) across all mutation endpoints (application creation, document upload, decision submission).
- **Automated Concurrency Testing:** Dedicated suite testing concurrent decision submissions, race conditions during document submission, and state transition conflicts.

### B. Evidence and Audit Integrity
- **Complete Provenance Record:** Every KYC/KYB decision must link directly to:
  - Original document version and cryptographic SHA-256 hash.
  - OCR engine version, model name, and parser version.
  - Verification provider ID, response transaction reference, and mode (`live`, `sandbox`, `mock`).
  - Risk engine rules triggered, risk score, and policy version.
  - Reviewer identity, timestamp, IP, and justification.
- **Tamper-Evident Hash Chain:**
  - Audit log entries form a cryptographic hash chain: `H_n = HMAC-SHA256(H_{n-1} || timestamp || event_data || tenant_id)`.
- **Signed Periodic Checkpoints:**
  - Audit chain roots are signed periodically (or batched) to prevent silent chain rewriting by database administrators.
- **Tamper Verification Tooling & Tests:**
  - Automated tests simulating altered, deleted, or reordered audit records, asserting immediate detection and alert generation.

### C. Sensitive Data Protection & PII Security
- **PII Classification:** Categorize all data attributes (Public, Internal, Confidential, Restricted-PII).
- **Envelope / Field-Level Encryption:** Sensitive identity fields (Aadhaar, PAN, SSN/ID numbers, full names, DOB) must be encrypted at rest using AES-GCM-256 before writing to Postgres.
- **Key Separation & Rotation:**
  - Application encryption keys, document storage keys, and database credential secrets must remain strictly separated.
  - System must support key rotation with key-version identifiers (`key_id:v1`).
- **Access Auditing & Purpose-Based ACL:**
  - Access to raw PII or decrypted documents must log user identity, role, timestamp, and business justification (`purpose`).
- **Zero Leakage:**
  - Log sanitizers, trace scrubbers, and metric filters to ensure zero raw PII is written to stdout, Datadog/Prometheus metrics, or Kafka event payload headers.

### D. OCR Quality & Governance
- **Versioned Ground-Truth Datasets:** Maintain standardized test datasets representing various document qualities, skews, and lighting conditions.
- **Field-Level Granular Metrics:**
  - Precision and recall measured per distinct document field: Document Number (PAN/ID), Full Name, Date of Birth, Expiration Date, Address.
- **Quality Indicators:**
  - Track false extraction rate, character error rate (CER), and confidence score calibration.
  - Monitor Small-to-Medium model escalation frequency.
- **Regression Benchmarks:** CI pipeline gates blocking model updates if field-level extraction drops below defined baselines.
- **Rollback Readiness:** Decoupled model weights and parsers enabling immediate rollback without schema disruption.

### E. Provider Reliability & Circuit Breakers
- **Health Monitoring & Circuit Breakers:**
  - Dynamic tracking of provider health (latency, error rates) with circuit breakers (e.g., fail-open to secondary provider or fail-safe to manual queue).
- **Transaction Reconciliation:**
  - Periodic reconciliation workers to resolve pending, ambiguous, or timed-out external provider transactions.
- **Deduplication:**
  - External provider request deduplication using hash of standardized identity attributes to avoid redundant third-party API costs.
- **Explicit Execution Modes:**
  - Every provider integration must explicitly record `mode: live | sandbox | mock` in the verification evidence. Provider results must never be fabricated.

### F. Database Resilience & Disaster Recovery
- **Backup & Restore Verification:** Automated testing of full and incremental database restores.
- **Point-in-Time Recovery (PITR):** Documented and tested PostgreSQL WAL archiving and restore procedures.
- **Zero-Downtime Migrations:** Expand/Contract migration pattern. Every migration must have a tested, verified down/rollback migration.
- **Interrupted Transaction Recovery:** Resilient worker loops handling database disconnections and mid-job worker termination via heartbeat locks.
- **Storage/DB Consistency Auditing:** Verification jobs reconciling MinIO object blobs against document database metadata.

### G. API & Contract Governance (Frontend Integration Kit)
- **OpenAPI 3.1 Specification as Source of Truth:**
  - Versioned API specs stored in repository.
  - Automated CI check preventing breaking API changes (`openapi-diff` / buf breaking equivalent).
- **Contract Compatibility & Type Generation:**
  - Generation of TypeScript interfaces and API clients directly into the `packages/frontend-integration-kit` directory.
- **Webhook Integrity:** HMAC signature headers (`X-Feonk-Signature`) for all outbound tenant webhooks.
- **Runnable Integration Examples:** Integration kit must contain executable mock scripts and tests validating frontend-to-backend workflows against local containers.

### H. Operational Governance & Compliance Dual Control
- **Separation of Duties (Maker-Checker):**
  - Application submitters (`API_CLIENT` or analyst) are strictly prohibited from approving their own applications (`HTTP 403 Forbidden`).
- **Four-Eyes Dual Control on High Risk & PEP:**
  - Applicants with high risk (`score >= 60`) or flagged with Politically Exposed Person (PEP) / sanctions hits require approval from two distinct compliance reviewers (`PENDING_SECOND_APPROVAL` state).
- **5 Granular Review Actions:**
  - Explicit compliance actions: `APPROVE`, `REJECT`, `REQUEST_MORE_INFO`, `ESCALATE`, and `SEND_TO_SENIOR`.
- **Mandatory Written Justifications:**
  - Every review action must provide a substantive written justification (minimum 10 characters) recorded in the tamper-evident audit log.
- **QA Auto-Approval Sampling:**
  - Automated 5–10% pseudorandom sampling (`SAMPLED_AUDIT`) on auto-approvals for manual human audit to prevent model drift and false negatives.
- **Reviewer Lock Leases & Queue Health:**
  - 15-minute exclusive reviewer lock leases (`POST /lock`) preventing concurrent reviewer collisions.
  - Real-time queue health & SLA tracking (`GET /api/v1/applications/queue/health`) auto-sweeping expired locks and tracking cases >24h.
- **Risk Override Auditing:**
  - If a reviewer overrides the algorithmic risk tier, the system records the discrepancy, prior score, reviewer tier, and written justification for model recalibration.

### I. Observability, Metrics & Centralized Logging
- **Prometheus Metrics (/metrics):**
  - Real-time endpoint exporting HTTP request rates, p95/p99 latencies, application state counts, reviewer actions, and SLA queue health.
- **Grafana Production Dashboard (Port 3000):**
  - Auto-provisioned dashboards covering KYC throughput, 5-action decision charts, provider circuit breakers, and real-time logs.
- **Centralized Loki Log Streaming (Port 3100):**
  - Single-line structured JSON logs (`RequestLogger`) with real-time zero-PII scrubbing (`[REDACTED_PAN]`, `[REDACTED_AADHAAR]`, `[REDACTED_EMAIL]`).
- **Kafka Management UI (Port 8085):**
  - Visual dashboard monitoring Kafka topics (`kyc.document.ocr.requested`), consumer lag, and partition health.

### J. Document Forensics, Prerequisite Enforcement & Live Government Gateways
- **Document Prerequisite Rule:**
  - Verification strictly requires an uploaded, non-quarantined document (`HTTP 400 Bad Request` if missing).
- **Document Forensics Engine:**
  - Binary & EXIF scan for digital editing software signatures (Adobe Photoshop, GIMP, Canva, PicsArt, Photopea).
  - ISO/IEC 7810 ID-1 standard aspect ratio ($85.60\text{ mm} \times 53.98\text{ mm} \approx 1.586$) and resolution checks.
  - PAN 10-char syntax validation, 4th char entity check, and 5th char surname correlation.
  - Automatic risk penalty (`RSK-DOC-003`, +50 points) and routing to compliance review on tamper detection.
- **Dual PAN Gateways & Aadhaar Offline Verification:**
  - **Cashfree PAN Sync (Primary REST Provider):** Real-time REST API integration returning validity, registered legal name, and individual/business classification.
  - **Income Tax Department SOAP Integration (Service ID 10001):** Fully compliant implementation of official *PAN Verification Service – Integrated e-Filing and CPC 2.0 (v1.0)*. Protocol: SOAP/XML with WS-Security 1.1, UsernameToken, 180s timestamp, Class 3 DSC, and field-level Y/N match responses (`pan_match`, `fullName_match`, `dob_match`).
  - **Aadhaar Secure QR & Offline XML:** UIDAI RSA-2048 offline signature verification and paperless offline XML extraction with zero central database lookups and verifiable temporary data deletion.

---

## 4. 14-Phase Implementation Roadmap & Explicit Acceptance Gates

| Phase | Description | Acceptance Gate |
|---|---|---|
| **Phase 0** | System Design, Threat Model & Multi-Tenant Specs | Architecture, threat model, data classification, and schema approved. |
| **Phase 1** | Local Infrastructure & Docker Profiles | Clean startup of `lite` and `full` Docker profiles with healthy status endpoints. |
| **Phase 2** | Auth, Tenant Management & RBAC | Strict multi-tenant isolation; cross-tenant attack tests pass with zero leaks. |
| **Phase 3** | KYC/KYB Workflow Core & State Engine | Atomic state transitions, optimistic locking, idempotent submissions verified. |
| **Phase 4** | Document Pipeline & Storage Isolation | Secure uploads (presigned URLs), virus scan stub, isolated S3/MinIO bucket quotas. |
| **Phase 5** | OCR Service & Extractor Framework | Multi-tier OCR (Small -> Medium fallback), field-level benchmark report passes. |
| **Phase 6** | Document Validation & Authenticity Rules | Rule engine evaluating document validity, expiration, tampered hashes, and cross-field checks. |
| **Phase 7** | External Provider Integrations | Pluggable providers with sandbox/mock modes, circuit breakers, and reconciliation jobs. |
| **Phase 8** | Risk Engine & Fraud Signals | Risk scoring pipeline, fraud signal evaluation, explainable risk breakdown. |
| **Phase 9** | Reviewer Operations & Decision Concurrency | Concurrent reviewer decision tests pass (no double-approvals, race conditions prevented). |
| **Phase 10** | Event Bus, Kafka & Outbox Pipeline | Outbox pattern with Kafka replay, idempotency consumer, worker failure recovery tests pass. |
| **Phase 11** | Frontend Integration Kit & API Governance | TypeScript types generated, OpenAPI breaking-change checks pass, integration tests execute. |
| **Phase 12** | Security Hardening, Audit & Compliance | Hash-chain verification, signed checkpoints, tamper detection, encryption key rotation tested. |
| **Phase 13** | Performance, DR & Production Readiness | Load testing (throughput & p99 latency), backup/restore test report, production sign-off. |

---

## 5. Mandatory Production Readiness Checklist

Before marking the platform ready for production deployment, the following 10 verification artifacts must be generated and signed off:

1. [x] **Concurrency Test Report:** Verification of zero double-decisions under high-concurrency race conditions. ([Report](docs/reports/01_concurrency_test_report.md))
2. [x] **OCR Evaluation Report:** Field-level precision/recall and confusion matrix across ground-truth datasets. ([Report](docs/reports/02_ocr_evaluation_report.md))
3. [x] **Provider Reliability Report:** Circuit breaker trip tests, retry behavior, and reconciliation accuracy. ([Report](docs/reports/03_provider_reliability_report.md))
4. [x] **Tenant Isolation Report:** Automated penetration suite testing tenant traversal across all endpoints and queries. ([Report](docs/reports/04_tenant_isolation_report.md))
5. [x] **Audit Integrity Report:** Tamper-evident hash chain verification and signed checkpoint validation. ([Report](docs/reports/05_audit_integrity_report.md))
6. [x] **Security & PII Assessment:** Static code analysis, field-level encryption verification, and log sanitization proof. ([Report](docs/reports/06_security_pii_assessment.md))
7. [x] **Backup & Restore Report:** Successful point-in-time recovery test from raw backup files. ([Report](docs/reports/07_backup_restore_report.md))
8. [x] **Load & Resilience Report:** p95/p99 latency targets under sustained load with worker failure injection. ([Report](docs/reports/08_load_resilience_report.md))
9. [x] **API Contract Sign-Off:** Complete Frontend Integration Kit validated against local test suite. ([Report](docs/reports/09_api_contract_signoff.md))
10. [x] **Known Limitations Register:** Documented operational constraints, capacity limits, and edge-case behaviors. ([Report](docs/reports/10_known_limitations_register.md))
