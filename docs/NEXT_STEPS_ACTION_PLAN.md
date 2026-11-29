# FEONK KYC — Next Steps & Production Action Plan

This document outlines the exact, actionable steps required to take the FEONK KYC/KYB platform from its current **~92% complete local development state** to **100% live production deployment**.

---

## Overview of Remaining Workstreams

```mermaid
flowchart TD
    subgraph Stream1 ["1. Live Provider Setup"]
        CF["Step 1: Cashfree Live Keys (5 mins)"]
        ITD["Step 2: Income Tax DSC & Agency Onboarding (Enterprise)"]
    end

    subgraph Stream2 ["2. Document & Features"]
        DOC2["Step 3: Upload 2nd Government PDF"]
        XMLUI["Step 4: Aadhaar Offline XML & Share Phrase UI"]
    end

    subgraph Stream3 ["3. DevOps & Deployment"]
        CLOUD["Step 5: Cloud Cluster & SSL Deployment (AWS/GCP/Docker)"]
        MON["Step 6: Production Monitoring & Backups"]
    end

    Stream1 --> Launch["🚀 100% Production Launch"]
    Stream2 --> Launch
    Stream3 --> Launch
```

---

## Step 1: Enable Live Cashfree PAN Verification (Estimated Time: 5 Minutes)

The Cashfree REST integration is already fully coded in `services/api/src/core/providers.py`. It currently runs in sandbox mode until live credentials are added.

### Action Checklist:
1. Log into your [Cashfree Merchant Dashboard](https://merchant.cashfree.com/).
2. Navigate to **Verification Suite** $\rightarrow$ **API Keys**.
3. Generate or copy your `App ID` and `Secret Key`.
4. Open `/Users/mustakimshaikh/Downloads/Ai-assiatant-KYC/.env` on your computer.
5. Update the following lines:
   ```env
   # Switch from sandbox to live
   PAN_PROVIDER_MODE=live
   PAN_PROVIDER_GATEWAY=cashfree

   # Cashfree Live Credentials
   CASHFREE_ENV=production
   CASHFREE_APP_ID=your_cashfree_production_app_id_here
   CASHFREE_SECRET_KEY=your_cashfree_production_secret_key_here
   ```
6. Restart the backend server (`make dev`).
7. **Verification:** Any verification submitted for a PAN card will now ping the live Income Tax Department records in real-time and return the exact legal registered name from the government database.

---

## Step 2: Income Tax Dept Official Government Integration (Service ID 10001)

The backend implementation in `IncomeTaxDeptSoapPanProvider` already conforms to the official *PAN Verification Service – Integrated e-Filing and CPC 2.0 (v1.0)* protocol. Live execution requires official agency authorization.

---

## Step 2B: Direct Government DigiLocker (MeitY / NeGD ₹0/call) Onboarding

The backend endpoints (`GET /api/v1/digilocker/authorize`, `GET /api/v1/digilocker/callback`, `POST /api/v1/digilocker/request-otp`, `POST /api/v1/digilocker/verify-otp`) are fully implemented and passing all automated test suites.

### Steps to Activate Live Direct Government DigiLocker:
1. **Register as Requester Organization (RO):** Submit registration on the [MeriPehchan / DigiLocker Partner Portal](https://partners.digilocker.gov.in/).
2. **Submit CERT-In Security Audit Report:** MeitY requires an external CERT-In empanelled cybersecurity audit certifying data isolation, zero-PII logging, and encrypted storage (FEONK's reports in `docs/reports/` provide the architecture for this audit).
3. **Obtain Production API Credentials:** Receive `Client ID`, `Client Secret`, and registered `Redirect URI`.
4. **Update `.env`:**
   ```env
   DIGILOCKER_PROVIDER_MODE=live
   DIGILOCKER_CLIENT_ID=your_registered_client_id
   DIGILOCKER_CLIENT_SECRET=your_registered_client_secret
   DIGILOCKER_REDIRECT_URI=https://your-domain.com/api/v1/digilocker/callback
   ```
5. **Cost Advantage:** ₹0.00/call (free of transaction fees), directly utilizing UIDAI's official OTP delivery infrastructure.

### Action Checklist:
1. **Agency Registration:**
   - Apply for access on the [Income Tax e-Filing Portal](https://eportal.incometax.gov.in/) as an **Eligible External Agency** (EEA).
   - Once approved by the Directorate of Income Tax (Systems), you will be assigned a designated **Agency Code / Client ID** and **Client Secret**.
2. **Obtain Class 3 Digital Signature Certificate (DSC):**
   - Purchase an authorized organization Class 3 DSC (e.g. from eMudhra, Capricorn, or VSign) with signing capability (`SHA256withRSA`).
   - Register the public certificate (`.cer` / `.crt`) in the e-Filing External Agency portal.
   - Export the private key + cert to a PKCS#12 bundle (`.p12` / `.pfx`).
3. **Configure Environment:**
   ```env
   INCOME_TAX_MODE=uat  # Test with UAT first, then switch to 'production'
   INCOME_TAX_CLIENT_ID=your_agency_client_id
   INCOME_TAX_CLIENT_SECRET=your_agency_client_secret
   INCOME_TAX_DSC_CERT_PATH=/path/to/registered_dsc_keystore.p12
   INCOME_TAX_DSC_PASSWORD=your_keystore_password
   ```
4. **Run Official Government Test Vectors:**
   - Run the 6 test scenarios defined in the government PDF:
     1. Successful match (`PAN=Y, fullName=Y, dob=Y`)
     2. Field mismatch (`PAN=Y, fullName=N, dob=N`)
     3. Duplicate Request ID rejection (`ERR_DUPLICATE_REQ_ID`)
     4. Inactive PAN response
     5. Invalid PAN syntax format check
     6. Expired / Invalid DSC signature test

---

## Step 3: Incorporate the 2nd Government Specification Document

You mentioned a **second government document** (in addition to the PAN Verification CPC 2.0 PDF).

### Action Checklist:
1. Provide the second document (e.g., KYB corporate registry verification, Aadhaar Offline e-KYC circular, or Passport MRZ specification).
2. The system will incorporate:
   - New document schemas into `services/api/src/models/entities.py`.
   - Extraction heuristics into `services/api/src/core/ocr_engine.py`.
   - New external provider adapters into `services/api/src/core/providers.py`.
   - Automated unit tests into `tests/unit/`.

---

## Step 4: Aadhaar Paperless Offline XML & Share Phrase UI

The backend verification logic for `UIDAI_OFFLINE_XML` is already implemented. The following adds an interactive drag-and-drop modal on the frontend console.

### Action Checklist:
1. **Frontend Modal on `/console`:**
   - Add a file drop-zone accepting `.zip` or `.xml` downloaded from UIDAI (`myaadhaar.uidai.gov.in`).
   - Add a 4-digit input field for the user's **Share Phrase**.
2. **API Endpoint Integration:**
   - Client sends `POST /api/v1/applications/{id}/documents/upload-xml` with `share_phrase=XXXX`.
   - System unzips, verifies UIDAI RSA signature, extracts demographic data, and immediately wipes temporary files to maintain zero-retention compliance.

---

## Step 5: Cloud Deployment (From Local to Production)

To transition from running on `127.0.0.1:8000` to a live production domain with SSL:

### Option A: Single Linux Server / VM (Docker Compose)
1. Provision an Ubuntu 22.04 LTS VM (minimum 8 GB RAM, recommended 16 GB).
2. Clone repository and copy `.env.production`.
3. Run the containerized stack:
   ```bash
   docker-compose --profile full up --build -d
   ```
4. Install Nginx and configure reverse proxy with Let's Encrypt SSL:
   ```bash
   sudo certbot --nginx -d kyc-api.yourcompany.com
   ```

### Option B: Cloud-Managed Infrastructure (AWS / GCP)
1. **Database:** AWS RDS PostgreSQL 16 (Multi-AZ) with automated WAL archiving for Point-In-Time Recovery (PITR).
2. **Object Storage:** AWS S3 (replace local MinIO) with private bucket ACL and KMS server-side encryption.
3. **Queue / Cache:** AWS ElastiCache Redis 7 + Amazon MSK (Managed Kafka).
4. **Compute:** Run `feonk-api` and `feonk-workers` as containerized tasks in AWS ECS Fargate or Kubernetes (EKS).

---

## Step 6: Production Launch Readiness Checklist

Before marking 100% production ready, verify the 10 production gates:

- [x] **Concurrency Test Report:** Zero double-decisions under concurrent race conditions. ([View Report](docs/reports/01_concurrency_test_report.md))
- [x] **OCR Evaluation Report:** Precision/recall baselines passed. ([View Report](docs/reports/02_ocr_evaluation_report.md))
- [x] **Provider Reliability Report:** Circuit breaker trips and deduplication verified. ([View Report](docs/reports/03_provider_reliability_report.md))
- [x] **Tenant Isolation Report:** Cross-tenant penetration attacks blocked. ([View Report](docs/reports/04_tenant_isolation_report.md))
- [x] **Audit Integrity Report:** HMAC-SHA256 chain and signed checkpoints verified. ([View Report](docs/reports/05_audit_integrity_report.md))
- [x] **Security & PII Assessment:** AES-GCM-256 encryption and zero-PII logging verified. ([View Report](docs/reports/06_security_pii_assessment.md))
- [ ] **Live Cashfree API Keys:** Entered in production `.env` (Step 1 above).
- [ ] **Income Tax DSC Onboarding:** Initiated with e-Filing Directorate (Step 2 above).
- [ ] **Production Domain & SSL:** Configured on cloud host (Step 5 above).
