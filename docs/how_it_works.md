# FEONK KYC — How It Works (System Architecture & Operational Guide)

This document provides a comprehensive, end-to-end explanation of how the **FEONK KYC & KYB Backend Platform** functions, detailing its architectural mechanics, cryptographic protections, workflow state transitions, and asynchronous processing pipelines.

---

## 1. High-Level System Architecture

FEONK KYC is built as an enterprise-grade, multi-tenant backend verification engine designed for financial institutions, fintechs, and corporate identity verifiers.

```mermaid
flowchart TD
    Client["Client Web / Mobile Application (Via Frontend Integration Kit)"]
    
    subgraph Ingress ["Perimeter & Ingress Layer"]
        Gateway["FastAPI Gateway"]
        TenantMid["TenantIsolationMiddleware (X-Tenant-ID & JWT Claims)"]
        IdempMid["IdempotencyMiddleware (Idempotency-Key Cache)"]
        LogMid["LoggingMiddleware (X-Correlation-ID & PII Scrubber)"]
    end

    subgraph CoreEngine ["Application & State Core"]
        AppSvc["Application Service (AES-GCM-256 PII Encryptor)"]
        StateEngine["Workflow State Engine (Optimistic Locking)"]
        RiskEngine["Explainable Risk & Fraud Engine"]
        LockMgr["Reviewer Lock Lease Manager"]
    end

    subgraph StorageData ["Encrypted Storage & Provenance"]
        Postgres[("PostgreSQL\n(Encrypted Rows, Version Columns)")]
        AuditChain[("Audit Hash Chain\n(HMAC-SHA256 & Signed Checkpoints)")]
        MinIO[("MinIO S3 Object Storage\n(Tenant-Isolated Presigned URLs)")]
        OutboxTable[("Transactional Outbox Table\n(Atomic Event Persistence)")]
    end

    subgraph AsyncPipeline ["Asynchronous Processing Layer"]
        OutboxRelay["Outbox Relay Worker"]
        OCRWorker["Multi-Tier OCR Worker (Small -> Medium)"]
        VerifWorker["External Authority Verifier (Circuit Breakers)"]
    end

    Client --> Gateway
    Gateway --> LogMid --> IdempMid --> TenantMid
    TenantMid --> AppSvc
    AppSvc --> StateEngine
    StateEngine --> Postgres
    AppSvc --> OutboxTable
    AppSvc --> AuditChain
    AppSvc --> MinIO
    OutboxTable -.-> OutboxRelay
    OutboxRelay --> OCRWorker
    OutboxRelay --> VerifWorker
```

---

## 2. End-to-End Onboarding Lifecycle Walkthrough

A customer verification journey flows through 10 distinct, auditable phases:

```mermaid
sequenceDiagram
    autonumber
    actor Customer as User / Client App
    participant API as FEONK API
    participant S3 as MinIO S3 Storage
    participant DB as PostgreSQL
    participant Outbox as Transactional Outbox
    participant Workers as Async Workers
    actor Reviewer as Compliance Officer

    Customer->>API: 1. POST /applications (PII, Type, Tenant)
    Note over API: Encrypts PII with AES-GCM-256
    API->>DB: Persists Application (Status=DRAFT, Version=1)
    API->>Outbox: Enqueues 'kyc.application.created'
    API-->>Customer: Returns Application ID & Version 1

    Customer->>API: 2. POST /applications/{id}/documents/presigned-upload
    API-->>Customer: Returns SigV4 Presigned PUT URL & Storage Path
    Customer->>S3: 3. Direct Binary Upload (PUT via presigned URL)

    Customer->>API: 4. POST /documents/{doc_id}/confirm (SHA-256, Size, MIME)
    Note over API: Runs Virus Scanner & Authenticity Check
    API->>Outbox: Enqueues 'kyc.document.ocr.requested'
    API-->>Customer: Document Status: pending_dispatch

    Customer->>API: 5. POST /applications/{id}/submit (Expected Version=1)
    Note over API: Validates transitions & optimistic lock
    API->>DB: Status: SUBMITTED, Version: 2
    API-->>Customer: Application SUBMITTED

    Workers->>Outbox: 6. Outbox Relay picks pending jobs
    Workers->>Workers: Runs Multi-Tier OCR & External Authority Check
    Workers->>DB: Updates OCR extractions & Provider Verifications

    Reviewer->>API: 7. POST /applications/{id}/risk-assessment
    Note over API: Evaluates document match, provider & sanctions signals
    API-->>Reviewer: Risk Score, Tier (LOW/MED/HIGH) & Signal Breakdown

    Reviewer->>API: 8. POST /applications/{id}/lock
    API-->>Reviewer: Grants 15-minute exclusive reviewer lease

    Reviewer->>API: 9. POST /applications/{id}/decisions (APPROVED, Expected Version=2)
    API->>DB: Status: APPROVED, Version: 3, Unique Decision Constraint Checked
    API->>Outbox: Enqueues 'kyc.application.decided'
    API-->>Reviewer: Final Decision Finalized

    Reviewer->>API: 10. GET /applications/{id}/pii?purpose=FINAL_AUDIT
    Note over API: Generates HMAC Audit Record linking user & purpose
    API-->>Reviewer: Decrypted PII Payload
```

---

## 3. Workflow State Engine & Concurrency Control

### Deterministic State Transitions
Applications transition strictly through authorized paths. Any attempt to skip states (e.g. `DRAFT` directly to `APPROVED`) or modify terminal states (`APPROVED`/`REJECTED`) is rejected with `HTTP 422 Unprocessable Content`.

```mermaid
stateDiagram-v2
    [*] --> DRAFT: Create Application
    DRAFT --> SUBMITTED: Attach Document & Submit
    SUBMITTED --> IN_REVIEW: Reviewer Locks / Manual Queue
    SUBMITTED --> APPROVED: Fast-Track Auto-Approve (Clean Risk)
    SUBMITTED --> REJECTED: Immediate Fraud / Policy Failure
    IN_REVIEW --> APPROVED: Reviewer Approves
    IN_REVIEW --> REJECTED: Reviewer Rejects
    IN_REVIEW --> ESCALATED: Escalate to Senior Fraud Specialist
    ESCALATED --> IN_REVIEW: Additional Evidence Provided
    ESCALATED --> APPROVED: Senior Sign-Off
    ESCALATED --> REJECTED: Senior Rejection
    APPROVED --> [*]: Immutable Terminal State
    REJECTED --> [*]: Immutable Terminal State
```

### Optimistic Locking & Conflict Prevention
1. **Entity Versioning:** Every application maintains an integer `version` (default 1).
2. **Version Match Assertions:** Any mutating request (`submit`, `decisions`) must pass `version: N`. If another reviewer or background job updated the application in the interim (`app.version != request.version`), the request is rejected with `HTTP 409 Conflict`.
3. **Database Unique Constraints:** A database-level unique constraint on `uq_single_active_decision` prevents race conditions where two simultaneous approvals/rejections could be written to the database.

---

## 4. Cryptographic Security & Audit Integrity

### AES-GCM-256 Field-Level PII Encryption
- **Envelope Encryption:** Identity attributes (Aadhaar, PAN, SSN, Legal Name, DOB) are never stored in plaintext.
- **Payload Format:** `v<key_version>:<nonce_b64>:<ciphertext_b64>`.
- **Randomized 96-bit Nonces:** Multiple encryptions of the identical plaintext yield completely distinct ciphertexts, thwarting frequency analysis.
- **Key Rotation:** `KeyRotationManager` enables zero-downtime rotation from `v1` to `v2` keys.

### Tamper-Evident HMAC-SHA256 Hash Chain
Every audit event forms an immutable cryptographic chain:

$$\mathcal{H}_n = \text{HMAC-SHA256}\Big(\mathcal{H}_{n-1} \parallel \text{timestamp} \parallel \text{canonical\_json}(\text{event\_data}) \parallel \text{tenant\_id}\Big)$$

- **Genesis Anchor:** Initial event chains from a fixed 64-character zero string (`000...000`).
- **Periodic Signed Checkpoints:** Every $N$ events, a cryptographic checkpoint signature is produced:
  $$\text{Checkpoint} = \text{HMAC-SHA256}(\text{"CHECKPOINT:"} \parallel \text{seq} \parallel \mathcal{H}_n \parallel \text{tenant\_id})$$
- **Tamper Detection:** The `AuditChainVerifier` validates the chain sequentially. Any database administrator modifying event payloads, altering sequences, or deleting records is immediately flagged with a critical security alert.

---

## 5. Document Pipeline, S3 Storage & Multi-Tier OCR

### Storage Isolation
- Client uploads never pass document binary payloads directly through the application server memory.
- The API creates AWS SigV4 presigned PUT URLs with strictly partitioned tenant keys:
  `tenants/{tenant_id}/applications/{application_id}/{document_id}/{filename}`
- Clients upload directly to MinIO/S3, eliminating memory pressure on developer machines.

### Antivirus & Authenticity Scanner
- Upon upload confirmation, the file's SHA-256 cryptographic hash, byte size, and MIME type are verified against safety policies.
- Known malicious patterns (such as the EICAR test string) or unsupported executable binaries are instantly flagged as `QUARANTINED`.

### Multi-Tier OCR Escalation
Designed to operate smoothly on resource-constrained 8 GB machines while scaling in production:
1. **Tier 1 (Small Model):** Uses `paddleocr-mobile-v4.1` with minimal memory footprint.
2. **Escalation Gate:** If average field confidence is $< 0.82$ (due to document skew, low lighting, or compression artifacts), the engine lazily loads and escalates to **Tier 2 (Medium Model)** (`paddleocr-server-v4.1`) to recalibrate character confidence.
3. **Field Parsers:** Deterministically extracts Document Numbers, Names, and Dates of Birth across PAN and Passport standards.

---

## 6. Transactional Outbox Pattern & Docker Profiles

```mermaid
flowchart LR
    subgraph AtomicTx ["Single Atomic DB Transaction"]
        Domain["Update Domain State\n(e.g. Document Uploaded)"]
        Outbox["Insert Outbox Record\n(Status: pending_dispatch)"]
        Domain --- Outbox
    end

    subgraph Relay ["Outbox Relay Engine"]
        Poller["Outbox Relay Poller"]
    end

    subgraph Profiles ["Execution Modes"]
        Lite["Lite Profile (8 GB Dev Laptop)\n- In-Process Local Dispatch\n- Redis Queue Relay"]
        Full["Full Profile (16 GB+ / Prod)\n- Apache Kafka Topics\n- Distributed Workers"]
    end

    AtomicTx --> Poller
    Poller --> Lite
    Poller --> Full
```

- **Zero Silent Event Loss:** No async task is dispatched via memory alone. Every job is committed to PostgreSQL in the exact same transaction as the domain entity update.
- **Lite Profile:** When Kafka is not running, jobs remain cleanly marked as `pending_dispatch` until processed by the in-process relay without losing events.
- **Full Profile:** In production, Kafka relays events with idempotent consumers and exponential backoff retry policies.

---

## 7. Reviewer Operations & Operational Governance

### 1. Separation of Duties (Maker-Checker)
- The user who created or submitted the KYC application (`submitter_id`) CANNOT review or approve it.
- Enforced at API and database level: attempting to approve one's own submission triggers an immediate `HTTP 403 Forbidden` (`Separation of Duties Violation`).

### 2. Five Review Actions (Not Just Approve / Reject)
Reviewers have granular control over application progression:
- `APPROVE`: Transitions to `APPROVED` (or `PENDING_SECOND_APPROVAL` if Four-Eyes is triggered).
- `REJECT`: Final rejection with immutable terminal state.
- `REQUEST_MORE_INFO`: Transitions to `REQUIRES_INFO`, allowing the applicant to upload refreshed/corrected documentation.
- `ESCALATE`: Transitions to `ESCALATED` for anti-fraud specialist investigation.
- `SEND_TO_SENIOR`: Routes to `SENIOR_REVIEW` queue for complex corporate ownership or escalated due diligence.

### 3. Mandatory Written Reasons
- Every review decision mandates a written justification (`min_length: 10`).
- Reasons are permanently persisted in `reviews` and hashed into the cryptographic audit chain.

### 4. Four-Eyes Principle on High-Risk & PEP Cases
- High-risk cases (`risk_tier == "HIGH"`) and Politically Exposed Persons (`is_pep_or_sanctioned == True`) cannot be finalized by a single reviewer.
- **First Reviewer:** Approval moves the case to `PENDING_SECOND_APPROVAL` and stamps `first_approver_id`.
- **Second Reviewer:** Must be a distinct authorized compliance officer (`second_approver_id != first_approver_id`). Approving as the same person raises `HTTP 403 Forbidden` (`Four-Eyes Violation`).

### 5. Auto-Approval QA Sampling (5–10% Drift Control)
- To prevent algorithm drift and catch false negatives, qualifying auto-approval cases are sampled (5–10%) and routed into `SAMPLED_AUDIT` for retrospective human QA inspection.

### 6. Review SLAs & Queue Health
- Monitored in real-time via `GET /api/v1/applications/queue/health`.
- Tracks age in queue, SLA warnings (> 12 hrs), SLA breaches (> 24 hrs), and auto-sweeps expired reviewer locks (15-min lease).

### 7. Risk Override Logging
- If a human reviewer overrides or disagrees with the system's algorithmic risk score:
  - System captures `system_risk_tier` vs `reviewer_risk_tier`.
  - Mandates a detailed `override_reason`.
  - Serves as regression data for periodically refining fraud and risk rules.
