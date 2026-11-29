# FEONK KYC — Master Architecture & Context Snapshot (v2.0)
## Complete Platform Blueprint, Implementation Specification & State Archive

> **Date of Snapshot:** 25 November 2026  
> **Repository:** `Ai-assiatant-KYC`  
> **Status:** ~98% Core Implementation Complete | 78/78 Automated Tests Passing (2.86s)  
> **Scope:** Backend Services, Worker Daemons, Storage Schemas, Cryptographic Foundations, Direct Government DigiLocker Engine, and Developer Verification Engine.

---

## 1. Executive Summary & Core Directives

FEONK KYC is an enterprise-grade Know Your Customer (KYC) and Know Your Business (KYB) verification backend platform designed for fintechs, banks, and licensed compliance verifiers.

### Primary Architectural Directives:
1. **Backend-Only Contract Governance:**
   - Strictly backend services, workers, schemas, cryptographic chains, and APIs.
   - Zero reviewer frontend dependency. Client integration is served via OpenAPI 3.1 specs, TypeScript contract types (`packages/frontend-integration-kit`), and the built-in zero-dependency Developer Console (`/console`).
2. **Resource-Conscious Docker Profiles:**
   - **Lite Profile (Default for 8 GB Laptops):** API, SQLite / PostgreSQL 16, Redis 7, MinIO S3 mock storage. Async tasks run via transactional outbox with in-process or Redis relay (`FEONK_EXECUTION_MODE=sync_dev`).
   - **Full Profile (16 GB+ / CI / Production):** Distributed Apache Kafka, KRaft, background worker daemons (OCR, Verification, Audit Relay).
3. **Multi-Tenant Hard Boundary Isolation:**
   - Row-level tenant filtering (`tenant_id`), token claims verification (`X-Tenant-ID`), and isolated S3/MinIO bucket quotas (`tenants/{tenant_id}/...`). Automated penetration suites assert zero cross-tenant leakage.
4. **Pluggable Provider Abstraction:**
   - Decoupled verification layer for PAN, Aadhaar, Passport, and Corporate Registry with sandbox and live modes. Zero business logic coupling to external provider response formats.
5. **Zero Silent Event Loss:**
   - Transactional outbox pattern: every background job dispatch is written to the outbox database table in the exact same atomic transaction as the domain entity update.

---

## 2. Comprehensive System Architecture Diagram

```mermaid
flowchart TD
    Client["Client Application / Developer Console (/console)"]

    subgraph IngressLayer ["1. Ingress & Security Perimeter"]
        Gateway["FastAPI Gateway Engine"]
        TenantMid["TenantIsolationMiddleware\n(Validates X-Tenant-ID against JWT Claims)"]
        IdempMid["IdempotencyMiddleware\n(Prevents Duplicate Request Submissions)"]
        LogMid["RequestLogger & Zero-PII Scrubber\n(Redacts PAN, Aadhaar, Emails from Logs)"]
    end

    subgraph DocPipeline ["2. Document Ingestion & AI OCR Pipeline"]
        S3Storage["MinIO / AWS S3 Object Storage\n(Presigned URLs with Tenant Partitioning)"]
        VirusScan["Antivirus Scanner\n(SHA-256 Hash, MIME & EICAR Check)"]
        OCREngine["Multi-Tier AI OCR Engine (Tesseract 5.5 LSTM)\n• Auto-Margin Bounding Box Cropping\n• Multi-PSM: Uniform (6), Layout (3), Digits (11)\n• Devanagari Noise Filter & Latin Name Extractor"]
        ForensicsEngine["Document Forensics Engine\n• Photoshop / Canva / GIMP Signature Scan\n• ISO/IEC 7810 ID-1 Aspect Ratio Check\n• PAN 5th-Char Surname Cross-Check"]
    end

    subgraph CoreEngine ["3. State Machine & Encryption Core"]
        AppService["Application Service Core"]
        Encryptor["Envelope Encryptor (AES-GCM-256)\n(Non-deterministic 96-bit IV Nonces)"]
        StateEngine["Workflow State Engine\n(Atomic State Transitions & Optimistic Locking)"]
        RiskEngine["Explainable Risk & Fraud Engine\n(0-100 Score, Penalties & PEP/Sanctions Check)"]
        LockManager["Reviewer Lock Lease Manager\n(15-Minute Exclusive Claim Leases)"]
    end

    subgraph Persistence ["4. Encrypted Storage & Audit Chain"]
        PostgresDB[("PostgreSQL 16 / Async SQLite\n(Encrypted PII Columns, version INT)")]
        OutboxTable[("Transactional Outbox Table\n(status: pending_dispatch)")]
        AuditChain[("Cryptographic Audit Hash Chain\n(H_n = HMAC-SHA256(H_n-1 || Data))")]
        Checkpoints[("Signed Audit Checkpoints\n(Prevents DBA Chain Rewriting)")]
    end

    subgraph ProviderLayer ["5. Dual PAN, Direct DigiLocker & Aadhaar Verification Layer"]
        Govt_DigiLocker["Direct Govt DigiLocker (₹0 / UIDAI OTP)\n• MeitY / NeGD OAuth 2.0 PKCE\n• UIDAI National Gateway OTP (VM-UIDAI)\n• UIDAI RSA-2048 Sig Check & Phone Cross-Match"]
        CF_PAN["Cashfree PAN Sync (REST/JSON)\n• Primary Production Gateway\n• Real-Time Validity & Legal Name"]
        SOAP_PAN["Income Tax Dept CPC 2.0 (Service ID 10001)\n• Official Government SOAP/XML\n• WS-Security, 180s Timestamp & DSC\n• Field-level Y/N Match (PAN, Name, DOB)"]
        UIDAI_QR["UIDAI Secure QR (Offline)\n• RSA-2048 Digital Signature Check\n• Zero Network Lookups to UIDAI"]
        UIDAI_XML["Paperless Offline e-KYC (XML)\n• 4-Digit Share Phrase Decryption\n• Verifiable Zero-Retention Deletion"]
    end

    subgraph Governance ["6. Compliance & Operational Governance"]
        MakerChecker["Separation of Duties (Maker-Checker)\n(Submitter != Reviewer Enforcement)"]
        FourEyes["Four-Eyes Dual Control\n(2 Compliance Approvals for High Risk / PEP)"]
        ReviewActions["5 Compliance Review Actions\n(APPROVE, REJECT, REQUEST_MORE_INFO, ESCALATE, SEND_TO_SENIOR)"]
        QASampling["QA Auto-Approval Sampling\n(5-10% Sampled Audits on Auto-Approvals)"]
        SLAMonitor["Queue Health & SLA Monitor\n(/api/v1/applications/queue/health)"]
    end

    Client --> Gateway
    Gateway --> LogMid --> IdempMid --> TenantMid
    TenantMid --> DocPipeline
    DocPipeline --> VirusScan --> S3Storage
    DocPipeline --> OCREngine --> ForensicsEngine
    TenantMid --> AppService
    AppService --> Encryptor --> PostgresDB
    AppService --> StateEngine --> OutboxTable
    AppService --> AuditChain --> Checkpoints
    StateEngine --> ProviderLayer
    ProviderLayer --> Govt_DigiLocker
    ProviderLayer --> CF_PAN
    ProviderLayer --> SOAP_PAN
    ProviderLayer --> UIDAI_QR
    ProviderLayer --> UIDAI_XML
    StateEngine --> RiskEngine
    StateEngine --> Governance
    Governance --> MakerChecker
    Governance --> FourEyes
    Governance --> LockManager
    Governance --> ReviewActions
    Governance --> QASampling
    Governance --> SLAMonitor
```

---

## 3. Workflow State Machine & Lifecycle Transitions

All state transitions are deterministic, validated in explicit transactions, and protected by optimistic locking (`version INT NOT NULL DEFAULT 1`).

```mermaid
stateDiagram-v2
    [*] --> DRAFT : Create Application (AES-GCM Encrypted)
    DRAFT --> SUBMITTED : Submit Case (Doc Prerequisite Satisfied)
    
    SUBMITTED --> IN_REVIEW : Acquired Reviewer Lock (15-min lease)
    SUBMITTED --> SAMPLED_AUDIT : QA Sample (5-10% Auto-Approval Audit)
    
    IN_REVIEW --> APPROVED : Reviewer APPROVE (Low/Medium Risk)
    IN_REVIEW --> REJECTED : Reviewer REJECT (Reason >= 10 chars)
    IN_REVIEW --> REQUEST_MORE_INFO : Reviewer REQUEST_MORE_INFO
    IN_REVIEW --> ESCALATED : Reviewer ESCALATE (Compliance/Fraud)
    IN_REVIEW --> SENIOR_REVIEW : Reviewer SEND_TO_SENIOR
    
    IN_REVIEW --> PENDING_SECOND_APPROVAL : Four-Eyes Rule Triggered (Score >= 60 OR PEP Hit)
    PENDING_SECOND_APPROVAL --> APPROVED : Second Reviewer APPROVE (Distinct Reviewer)
    PENDING_SECOND_APPROVAL --> REJECTED : Second Reviewer REJECT
    
    REQUEST_MORE_INFO --> SUBMITTED : Applicant Submits Clarification
    SENIOR_REVIEW --> APPROVED : Senior Reviewer Decision
    SENIOR_REVIEW --> REJECTED : Senior Reviewer Decision
    ESCALATED --> REJECTED : Fraud Confirmed
    SAMPLED_AUDIT --> APPROVED : Audit Passed
    
    APPROVED --> [*] : Terminal State (Immutable)
    REJECTED --> [*] : Terminal State (Immutable)
```

---

## 4. Dual PAN Verification & Aadhaar Offline Modules

### A. Income Tax Department CPC 2.0 SOAP Service (`IncomeTaxDeptSoapPanProvider`)
- **Specification Source:** Official Government *PAN Verification Service – Integrated e-Filing and CPC 2.0, Version 1.0 (29 April 2022)*.
- **Service ID:** `10001`
- **Protocol:** SOAP 1.2 / XML with WS-Security 1.1 (`wsse:Security`).
- **Authentication Envelope:**
  - `wsse:UsernameToken` with `PasswordDigest` and unique nonce.
  - `wsu:Timestamp` with 180-second expiry window.
  - Digital Signature Certificate: Registered Class 3 DSC (`SHA256withRSA`).
  - Encryption: e-Filing public key envelope.
- **Request Parameters:** Mandatory `pan`, `fullName`, `dob`; Optional `firstName`, `middleName`, `surname`, `gender`.
- **Response Structure:** Individual parameter match indicators:
  `{"pan_match": "Y", "fullName_match": "Y", "dob_match": "Y", "gender_match": "Y", "status": "OPERATIVE", "seeding_status": "LINKED"}`.
- **Official Scenarios Covered:** Duplicate Request IDs (`ERR_DUPLICATE_REQ_ID`), inactive PAN, invalid DSC, timeout/circuit breaker trips.

### B. Cashfree PAN Sync REST Provider (`CashfreePanProvider`)
- **Protocol:** REST/JSON (`POST /verification/pan`).
- **Operational Role:** Primary production gateway for real-time validity, registered legal name, and PAN type classification.
- **Classification:** Maps 4th character: `P` (Individual), `C` (Company), `F` (Firm/Partnership), `H` (HUF), `T` (Trust).
- **Execution Modes:** Zero-credential simulated sandbox + live production via `CASHFREE_APP_ID` & `CASHFREE_SECRET_KEY`.

### C. UIDAI Secure QR Offline Verification (`AadhaarSecureQRProvider`)
- **UIDAI Specification:** 2048-bit RSA signature validation on offline QR codes (V1/V2).
- **Offline Guarantee:** Decompresses demographic data without making any network lookup to UIDAI servers.
- **Privacy Standard:** Returns masked reference `XXXX-XXXX-4043`; zero raw biometric or 12-digit number retention.

### D. UIDAI Paperless Offline e-KYC XML (`AadhaarOfflineXMLProvider`)
- **UIDAI Specification:** Password-protected ZIP/XML with 4-character user share phrase.
- **Verifiable Zero-Retention Deletion:** Unpacks, validates XML digital signature, extracts demographics, and immediately wipes raw files.

---

## 5. AI Document OCR & Scanner Pipeline (`ocr_engine.py`)

1. **Auto-Bounding Box Cropping:**
   - Detects non-white pixels (`arr < 238`) on flatbed A4 scans.
   - Automatically crops the card rectangle with padding, eliminating empty borders that confuse standard OCR layout analyzers.
2. **Multi-PSM Scanning (`--oem 1` LSTM):**
   - Page Segmentation Mode 6 (`--psm 6`): Reads uniform text blocks for name and header lines.
   - Page Segmentation Mode 3 (`--psm 3`): Standard multi-column page analysis.
   - Page Segmentation Mode 11 (`--psm 11`): Sparse text analysis for bottom 12-digit Aadhaar numbers printed across separate blocks.
3. **Devanagari Noise Filter & Latin Name Extractor:**
   - Blacklists Devanagari disclaimer tokens and ASCII artifacts (`SINES`, `TRACT`, `FEAR`, `ATET`).
   - Cleanly captures English names formatted with titles (`Md Shadab Azam Ansari`).
   - Normalizes dates of birth to ISO `YYYY-MM-DD` (`1995-10-25`) for native HTML `<input type="date">` auto-fill.

---

## 6. Document Forensics Engine (`forensics.py`)

- **Editing Software Scans:** Binary-level string and EXIF metadata scans targeting Adobe Photoshop, GIMP, Canva, PicsArt, Photopea, Pixelmator, and Snapseed.
- **Aspect Ratio Validation:** Checks against ISO/IEC 7810 ID-1 standard ($85.60\text{ mm} \times 53.98\text{ mm} \approx 1.586$).
- **Tax ID Structural Rules:** Validates 10-character PAN structure, 4th character entity type, 5th character applicant surname correspondence, and 12-digit UIDAI format.
- **Tamper Penalties:** Detections trigger risk penalty `RSK-DOC-003` (+50 points) and route applications to mandatory compliance review.

---

## 7. API Endpoint Catalog (All 20 Endpoints)

| Method | Path | Role / Permission | Purpose |
|---|---|---|---|
| `GET` | `/health` | Public | System health check (DB, Redis, Uptime) |
| `GET` | `/metrics` | Public | Prometheus operational & latency metrics |
| `GET` | `/console` | Public | Interactive developer testing console |
| `POST` | `/api/v1/ocr/scan` | Tenant Scope | AI OCR scan, form auto-fill & forensics |
| `POST` | `/api/v1/applications` | `applications:write` | Create KYC/KYB application (AES-GCM encryption) |
| `GET` | `/api/v1/applications/{id}` | `applications:read` | Read application details & decrypted fields |
| `POST` | `/api/v1/applications/{id}/submit` | `applications:write` | Submit case (enforces document prerequisite) |
| `POST` | `/api/v1/applications/{id}/documents/presigned-upload` | `applications:write` | Get S3 presigned PUT URL |
| `POST` | `/api/v1/applications/{id}/documents/{doc_id}/confirm` | `applications:write` | Confirm document upload & trigger antivirus |
| `POST` | `/api/v1/applications/{id}/documents/upload` | `applications:write` | Direct document upload with inline OCR |
| `POST` | `/api/v1/applications/{id}/verifications` | `applications:read` | Trigger external verification (Cashfree / SOAP / QR) |
| `POST` | `/api/v1/applications/{id}/risk-assessment` | `applications:read` | Run risk engine & generate fraud breakdown |
| `POST` | `/api/v1/applications/{id}/lock` | `applications:review` | Claim 15-min exclusive reviewer lock lease |
| `POST` | `/api/v1/applications/{id}/decisions` | `applications:review` | Submit review decision (5 actions, Four-Eyes) |
| `GET` | `/api/v1/applications/{id}/audit-trail` | `audit:read` | View tamper-evident audit hash chain |
| `GET` | `/api/v1/applications/queue/health` | `applications:read` | Real-time SLA queue metrics & expired lock sweeper |
| `GET` | `/api/v1/digilocker/authorize` | Public / Tenant | OAuth 2.0 PKCE authorization redirect URL generator |
| `GET` | `/api/v1/digilocker/callback` | Public / Redirect | OAuth 2.0 authorization code exchange & console redirect |
| `POST` | `/api/v1/digilocker/request-otp` | Tenant Scope | Direct Govt DigiLocker/UIDAI OTP dispatch (₹0/call) |
| `POST` | `/api/v1/digilocker/verify-otp` | Tenant Scope | Verify OTP, validate UIDAI RSA-2048 sig, auto-populate application |

---

## 8. Test Suite Verification & Quality Gates

The test suite consists of **78 automated tests** passing in **2.86 seconds**:

```
======================== 78 passed, 8 warnings in 2.86s ========================
```

- **Direct Govt DigiLocker Suite (`tests/unit/test_digilocker_direct_govt.py`):**
  - PKCE code challenge and HMAC state parameter generation.
  - 12-digit Aadhaar syntax verification (cannot start with 0 or 1).
  - 6-digit OTP verification with UIDAI RSA-2048 digital signature validation.
  - Automated application creation, AES-GCM-256 field encryption, and zero-retention XML deletion.
- **Concurrency Suite (`tests/concurrency`):**
  - High-concurrency race condition testing (simultaneous approvals/rejections rejected via DB locks).
  - Reviewer lock lease exclusivity tests.
- **Security & RBAC Suite (`tests/unit/test_cross_tenant_attack.py`):**
  - Cross-tenant header spoofing attacks blocked.
  - Forged JWT signature attacks rejected (`HTTP 401`).
  - Unauthorized role permission attempts blocked (`HTTP 403`).
- **Forensics & Integrity Suite (`tests/unit/test_forensics_and_verification.py`):**
  - Photoshop tamper detection verified.
  - PAN surname mismatch detection verified.
  - Mandatory document upload prerequisite enforcement verified.
- **Provider & Circuit Breaker Suite (`tests/unit/test_providers_and_circuit_breaker.py`):**
  - Cashfree PAN Sync sandbox verification.
  - Income Tax Dept CPC 2.0 SOAP (Service ID 10001) verification.
  - Aadhaar Secure QR & Offline XML verification.
  - Circuit breaker trip & recovery tests.
  - Request deduplication cache verified.
- **Operational Governance Suite (`tests/unit/test_operational_governance.py`):**
  - Separation of duties enforcement (submitter cannot approve).
  - Four-Eyes dual control for high-risk / PEP applicants.
  - Mandatory written justification enforcement ($\ge 10$ characters).
  - QA auto-approval sampling verification.

---

## 9. Current Environment & Readiness Register

| Component | Current State | Live Production Switch Requirement |
|---|---|---|
| **API Server** | Running on `127.0.0.1:8000` | Deploy with `make up-full` or Kubernetes |
| **Cashfree PAN Provider** | Running in Sandbox mode | Add `CASHFREE_APP_ID` & `CASHFREE_SECRET_KEY` in `.env` |
| **Income Tax Dept SOAP** | Compliant Sandbox Simulation | Obtain Client ID & Class 3 DSC certificate |
| **Aadhaar QR / XML** | Implemented (Offline Crypto) | Fully independent of network credentials |
| **PII Encryption** | AES-GCM-256 active (`key_id:v1`) | Store `PII_MASTER_KEY` in AWS KMS / Vault |
| **Audit Hash Chain** | HMAC-SHA256 active | Periodically export signed checkpoints |
| **Database** | SQLite Dev / Postgres 16 | Use Managed RDS PostgreSQL (Multi-AZ) |
| **Object Storage** | Local MinIO S3 | Connect to AWS S3 bucket |

---

*End of Master Context Snapshot.*
