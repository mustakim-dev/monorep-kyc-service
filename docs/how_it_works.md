# FEONK KYC — How It Works (System Architecture & Operational Guide)

This document provides a comprehensive, end-to-end explanation of how the **FEONK KYC & KYB Backend Platform** functions, detailing its architectural mechanics, cryptographic protections, workflow state transitions, and asynchronous processing pipelines.

---

## 1. High-Level System Architecture

FEONK KYC is built as an enterprise-grade, multi-tenant backend verification engine designed for financial institutions, fintechs, and corporate identity verifiers.

```mermaid
flowchart TD
    Client["Client Web / Mobile Application / Developer Console (/console)"]

    subgraph Ingress ["1. Ingress & Perimeter Security Layer"]
        Gateway["FastAPI Gateway Engine"]
        TenantMid["TenantIsolationMiddleware (X-Tenant-ID & JWT Claims Validation)"]
        IdempMid["IdempotencyMiddleware (Idempotency-Key Header Cache)"]
        LogMid["RequestLogger & Zero-PII Scrubber (Redacts PAN, Aadhaar, Emails)"]
    end

    subgraph DocPipeline ["2. Document Ingestion, Forensics & AI OCR"]
        MinIOS3["MinIO / AWS S3 Object Storage (Tenant Presigned PUT URLs)"]
        VirusScan["Antivirus Scanner (SHA-256 Hash, MIME & EICAR Check)"]
        OCREngine["Multi-Tier AI OCR Engine (Tesseract 5.5 LSTM)\n• Auto-Margin Bounding Box Cropping\n• Multi-PSM: Uniform (6), Layout (3), Digits (11)\n• Devanagari Noise Filter & English Name Extractor"]
        Forensics["Document Forensics Engine\n• Photoshop / Canva / GIMP Signature Scan\n• ISO/IEC 7810 ID-1 Aspect Ratio Check (1.586)\n• PAN 5th-Char Surname Cross-Check"]
    end

    subgraph CoreEngine ["3. State Machine & Encryption Core"]
        AppSvc["Application Service Core"]
        Encryptor["Envelope Encryptor (AES-GCM-256, 96-bit Nonces, key_id:v1)"]
        StateEngine["Workflow State Engine (Optimistic Locking version INT)"]
        RiskEngine["Explainable Risk & Fraud Engine (0-100 Score, PEP Penalty)"]
        LockMgr["Reviewer Lock Lease Manager (15-Minute Exclusive Leases)"]
    end

    subgraph StorageData ["4. Encrypted Storage & Provenance"]
        PostgresDB[("PostgreSQL 16 / Async SQLite (Encrypted PII, version INT)")]
        OutboxTable[("Transactional Outbox Table (status: pending_dispatch)")]
        AuditChain[("Cryptographic Audit Hash Chain (H_n = HMAC-SHA256(H_n-1 || Data))")]
        Checkpoints[("Signed Audit Checkpoints (Detects DBA Database Rewriting)")]
    end

    subgraph VerificationGateways ["5. Dual PAN, Direct DigiLocker & Aadhaar Verification Layer"]
        Govt_DigiLocker["Direct Govt DigiLocker (₹0 / UIDAI OTP)\n• MeitY / NeGD OAuth 2.0 PKCE\n• UIDAI National Gateway OTP (VM-UIDAI)\n• UIDAI RSA-2048 Sig Check & Phone Cross-Match"]
        CF_PAN["Cashfree PAN Sync (REST/JSON)\n• Primary Production Gateway\n• Real-Time Validity & Legal Name"]
        SOAP_PAN["Income Tax Dept CPC 2.0 (Service ID 10001)\n• Official Government SOAP/XML\n• WS-Security, 180s Timestamp & DSC\n• Field-level Y/N Match (PAN, Name, DOB)"]
        UIDAI_QR["UIDAI Secure QR (Offline)\n• RSA-2048 Digital Signature Check\n• Zero Network Lookups to UIDAI"]
        UIDAI_XML["Paperless Offline e-KYC (XML)\n• 4-Digit Share Phrase Decryption\n• Verifiable Zero-Retention Deletion"]
    end

    subgraph Governance ["6. Compliance & Operational Governance"]
        MakerChecker["Separation of Duties (Maker-Checker, Submitter != Reviewer)"]
        FourEyes["Four-Eyes Dual Control (2 Reviewers for High Risk / PEP)"]
        ReviewActions["5 Compliance Review Actions (APPROVE, REJECT, REQUEST_MORE_INFO, ESCALATE, SEND_TO_SENIOR)"]
        QASample["QA Auto-Approval Sampling (5-10% Sampled Audits)"]
        QueueSLA["Queue Health & SLA Monitor (/api/v1/applications/queue/health)"]
    end

    Client --> Gateway
    Gateway --> LogMid --> IdempMid --> TenantMid
    TenantMid --> DocPipeline
    DocPipeline --> VirusScan --> MinIOS3
    DocPipeline --> OCREngine --> Forensics
    TenantMid --> AppSvc
    AppSvc --> Encryptor --> PostgresDB
    AppSvc --> StateEngine --> OutboxTable
    AppSvc --> AuditChain --> Checkpoints
    StateEngine --> VerificationGateways
    VerificationGateways --> Govt_DigiLocker
    VerificationGateways --> CF_PAN
    VerificationGateways --> SOAP_PAN
    VerificationGateways --> UIDAI_QR
    VerificationGateways --> UIDAI_XML
    StateEngine --> RiskEngine
    StateEngine --> Governance
    Governance --> MakerChecker
    Governance --> FourEyes
    Governance --> LockMgr
    Governance --> ReviewActions
    Governance --> QASample
    Governance --> QueueSLA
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

## 6. External Authority Verification Architecture & Dual PAN Providers

FEONK KYC implements an enterprise provider abstraction pattern with circuit breaker resilience, deduplication, and zero business logic coupling to third parties.

### Two Distinct PAN Verification Integrations
1. **Cashfree PAN API (Primary Practical REST Gateway):**
   - **Protocol:** REST / JSON Sync API (`POST /verification/pan`).
   - **Operational Role:** Primary production gateway for real-time verification of validity, registered legal name, and PAN type (Individual vs Business).
   - **Modes:** Fully functional `sandbox` simulation with test vectors and zero-credential developer setup, plus instant switch to `live` mode via `CASHFREE_APP_ID` & `CASHFREE_SECRET_KEY`.
2. **Income Tax Department Official e-Filing & CPC 2.0 (Service ID 10001):**
   - **Specification Source:** Official Government *PAN Verification Service – Integrated e-Filing and CPC 2.0, Version 1.0 (29 April 2022)*.
   - **Protocol:** SOAP/XML with `wsse:Security`, `UsernameToken`, 180s `wsu:Timestamp` expiry, registered Class 3 DSC Digital Signature (X.509), and e-Filing public key encryption envelope.
   - **Endpoints:**
     - UAT: `https://uatservices.incometax.gov.in/iecuat/uat/CommVerServiceImplService/verifyDetails`
     - Production: `https://services.incometax.gov.in/iec/api/CommVerServiceImplService/verifyDetails`
   - **Parameters:** Submits mandatory PAN, Full Name, DOB, and optional First/Middle/Surname and Gender.
   - **Return Structure:** Yields field-level boolean verification (`pan_match: Y`, `fullName_match: Y/N`, `dob_match: Y/N`). Does NOT expose the entire tax database; asserts correctness of submitted identity attributes.
   - **Compliance:** Includes complete error simulation (duplicate request IDs, invalid DSC, inactive PAN, service unavailable).

### Aadhaar & DigiLocker Verification Services
In strict accordance with the Aadhaar Act, MeitY / NeGD guidelines, and UIDAI regulations, FEONK KYC enforces privacy-preserving verification without storing raw biometrics or retaining sensitive payloads:

1. **Direct Government DigiLocker (₹0 / UIDAI OTP Direct Gateway):**
   - **Cost:** ₹0.00 / verification (Direct MeitY / NeGD government integration).
   - **Citizen OTP Delivery:** UIDAI directly dispatches the 6-digit OTP to the citizen's registered mobile number / email from official government gateways (`VM-UIDAI`). Commercial servers never spoof or handle raw telecom dispatch.
   - **Two Integration Modes:**
     - **OAuth 2.0 with PKCE:** Standard web redirect flow (`GET /api/v1/digilocker/authorize`) generating cryptographic `code_verifier` and HMAC-SHA256 signed `state` tokens, with callback token exchange (`GET /api/v1/digilocker/callback`).
     - **Direct Government OTP API:** Direct headless integration (`POST /api/v1/digilocker/request-otp` & `POST /api/v1/digilocker/verify-otp`) performing strict 12-digit Aadhaar syntax verification (cannot start with 0 or 1), 6-digit OTP verification, UIDAI RSA-2048 offline signature validation, and auto-population into encrypted application records.
   - **Zero Retention:** Immediately upon signature verification, raw temporary XML payloads are wiped from memory and disk.

2. **UIDAI Secure QR Verification (`UIDAI_SECURE_QR_OFFLINE`):**
   - Decodes compressed demographic data from the 2048-bit RSA signed QR code printed on physical/e-Aadhaar cards.
   - Verifies the digital signature locally using the UIDAI Public Certificate.
   - Demographics are extracted offline with zero network requests to UIDAI.

3. **UIDAI Paperless Offline e-KYC XML (`UIDAI_OFFLINE_XML`):**
   - Decrypts password-protected e-KYC XML using the user-provided 4-character share phrase.
   - Validates the XML signature and enforces **verifiable zero-retention**: the raw XML and share phrase are immediately deleted, retaining only the cryptographic verification hash and masked reference (`XXXX-XXXX-1234`).

---

## 7. Transactional Outbox Pattern & Docker Profiles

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

---

## 8. Document Forensics, Tamper Detection & Government Registry Gateways

### 1. Document Upload Prerequisite Enforcement
- Verification cannot be executed on an application without an uploaded proof-of-identity document.
- If a client or reviewer calls `POST /api/v1/applications/{id}/verifications` before a document has been uploaded or if the document failed security scans, the API strictly rejects the call with `HTTP 400 Bad Request`.

### 2. Digital Forensics & Tamper Detection Pipeline
Every uploaded physical document passes through the `DocumentForensicsEngine`:
1. **Metadata & Software Forensics:** Scans raw file bytes and EXIF packets (`0x0131` software tag, XMP packets) for image manipulation software signatures (`Adobe Photoshop`, `GIMP`, `Canva`, `PicsArt`, `Photopea`, `Pixelmator`).
2. **Physical Geometry & Aspect Ratio:** Compares scanned dimensions against the **ISO/IEC 7810 ID-1 standard** (PAN card ratio $85.60\text{ mm} \times 53.98\text{ mm} \approx 1.586 \pm 15\%$). Abnormal stretching or cropping raises an anomaly flag.
3. **Algorithmic Checksum & Surname Correlation:** 
   - 4th character must match entity type (`P` for Individual).
   - 5th character must match the first letter of the applicant's surname (e.g., "Rahul Sharma" $\rightarrow$ 5th char must be `S`).
4. **Automated Risk Escalation:**
   - Any document flagged as `TAMPERED` triggers risk rule `RSK-DOC-003` (+50 risk points), which escalates the application to `HIGH` risk, halts auto-approval, and forces manual compliance review.

### 3. Government Verification Gateways (Live vs Sandbox)
- **Sandbox Mode (Default):** Returns realistic government response structures simulating official NSDL / Income Tax Department registries without incurring third-party API costs. The API and Developer Console clearly label output with `execution_mode: "sandbox"` and provide the exact government data schema (`status: "OPERATIVE"`, `seeding_status: "LINKED"`).
- **Live Mode:** By setting `PAN_PROVIDER_MODE=live` and `PAN_PROVIDER_API_KEY` in `.env`, the system establishes an authenticated HTTPS connection to licensed GSP / government aggregator gateways (**Surepass**, **Cashfree**, **Karza**). It retrieves real-time taxpayer status from the Income Tax Department and records the official transaction reference in the cryptographic audit trail.
