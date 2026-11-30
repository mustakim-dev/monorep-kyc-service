# FEONK KYC — Frontend & Client Integration Kit (SDK)

This package contains the official TypeScript API client, contract types, OpenAPI 3.1 specification, and integration guidelines for connecting web, mobile, and server client applications to the **FEONK KYC & KYB Backend Platform**.

---

## 1. Quick Integration Flow Diagram

```mermaid
sequenceDiagram
    autonumber
    actor User as Citizen / Applicant
    participant Client as Frontend (Web / Mobile / React)
    participant Gateway as FEONK KYC Backend API
    participant Govt as Govt Gateway (DigiLocker / UIDAI / Cashfree)
    actor Reviewer as Compliance Officer

    rect rgb(238, 242, 255)
    Note over Client,Gateway: OPTION A: Direct Govt DigiLocker (₹0 / UIDAI OTP)
    User->>Client: 1. Enters 12-digit Aadhaar & Phone Number
    Client->>Gateway: POST /api/v1/digilocker/request-otp (aadhaar, phone, email)
    Gateway->>Govt: Dispatches OTP via UIDAI National Gateway (VM-UIDAI)
    Govt-->>User: SMS OTP received on registered mobile (ending in 4043)
    User->>Client: 2. Enters 6-digit OTP (e.g. 123456)
    Client->>Gateway: POST /api/v1/digilocker/verify-otp (session_id, otp)
    Gateway->>Govt: Pulls e-Aadhaar XML & validates UIDAI RSA-2048 Sig
    Gateway-->>Client: Returns verified demographics & auto-creates Application
    end

    rect rgb(240, 253, 244)
    Note over Client,Gateway: OPTION B: AI OCR Document Upload & Manual Intake
    User->>Client: 3. Selects PAN / Passport Image
    Client->>Gateway: POST /api/v1/ocr/scan (multipart image/pdf)
    Gateway-->>Client: Auto-extracted Name, DOB, Tax ID, and Forensics Check
    Client->>Gateway: POST /api/v1/applications (Full Legal Details)
    Client->>Gateway: POST /api/v1/applications/{id}/submit (version lock)
    end

    rect rgb(254, 242, 242)
    Note over Gateway,Reviewer: COMPLIANCE & MAKER-CHECKER REVIEW
    Gateway->>Gateway: Assesses Fraud Risk (0-100 Score)
    Reviewer->>Gateway: POST /api/v1/applications/{id}/lock (15-min lease)
    Reviewer->>Gateway: POST /api/v1/applications/{id}/decisions (APPROVE/REJECT)
    Gateway-->>Client: Webhook notification: kyc.application.approved
    end
```

---

## 2. Mandatory HTTP Headers

Every API request from your frontend client or backend server to FEONK KYC must include:

| Header | Required? | Example Value | Purpose |
| :--- | :---: | :--- | :--- |
| `X-Tenant-ID` | **YES** | `tenant_fintech_alpha` | Enforces multi-tenant data isolation at SQL and storage path level. |
| `Authorization` | Conditional | `Bearer <JWT_TOKEN>` | Required for protected endpoints (creating cases, review decisions, viewing PII). Public endpoints like `/health` and `/console` do not require it. |
| `Content-Type` | **YES** | `application/json` (or `multipart/form-data`) | Payload encoding. |
| `Idempotency-Key`| Optional | `uuid-v4-string-here` | Guarantees safe retries on network dropouts without duplicate charges. |

---

## 3. Complete Integration Cheat Sheet & Field Reference

### Flow 1: Direct Government DigiLocker (₹0 / UIDAI OTP)

#### Step 1A: Request UIDAI OTP
- **Endpoint:** `POST /api/v1/digilocker/request-otp`
- **Request Payload:**
```json
{
  "aadhaar_number": "2003 1377 4043",
  "phone_number": "+91 98765 44043",
  "email": "user@example.com",
  "application_id": null
}
```
- **Field Validations:**
  - `aadhaar_number` (string): Must be exactly 12 digits, cannot start with `0` or `1`. Spaces and hyphens are automatically stripped.
  - `phone_number` (optional string): Format `+91 XXXXXXXXXX`.
  - `email` (optional string): Valid email address syntax.
- **Success Response (`HTTP 200`):**
```json
{
  "session_id": "dl_otp_7e48b3c94d6e9a2b",
  "status": "OTP_DISPATCHED",
  "message": "Government Aadhaar OTP dispatched successfully via UIDAI National Gateway.",
  "masked_target": "Mobile registered with UIDAI ending in *******4043 and linked email",
  "expires_in_seconds": 600,
  "test_otp_hint": "Enter 123456 to verify test citizen instantly"
}
```

#### Step 1B: Verify OTP & Pull e-Aadhaar
- **Endpoint:** `POST /api/v1/digilocker/verify-otp`
- **Request Payload:**
```json
{
  "session_id": "dl_otp_7e48b3c94d6e9a2b",
  "otp": "123456",
  "security_pin": "123456"
}
```
- **Field Validations:**
  - `session_id` (string): Returned from Step 1A.
  - `otp` (string): Exactly 6 numeric digits.
- **Success Response (`HTTP 200`):**
```json
{
  "status": "VERIFIED_SUCCESS",
  "verification_source": "Government of India - DigiLocker & UIDAI (Direct RO API)",
  "is_government_authenticated": true,
  "cost_incurred": "₹0.00 (Free Government API)",
  "verified_demographics": {
    "full_name": "MD SHADAB AZAM ANSARI",
    "dob": "1995-10-25",
    "gender": "Male",
    "masked_aadhaar": "XXXX-XXXX-4043",
    "address": "Bhavedepur Ward No 23, Sitamarhi, Bihar 843302"
  },
  "uidai_signature_valid": true,
  "phone_matched_aadhaar": true,
  "application_updated": true
}
```

---

### Flow 2: Form Intake & Case Creation

#### Create Application (with Encrypted PII)
- **Endpoint:** `POST /api/v1/applications`
- **Request Payload:**
```json
{
  "customer_type": "INDIVIDUAL",
  "full_name": "AARAV SHARMA",
  "dob": "1992-04-10",
  "tax_id": "ABCDE1234F",
  "phone_number": "+91 98765 44043",
  "email": "aarav.sharma@example.com",
  "policy_version": "v1.0",
  "is_pep_or_sanctioned": false
}
```
- **Field Validations:**
  - `customer_type` (string): `"INDIVIDUAL"` or `"BUSINESS"`.
  - `full_name` (string): Legal name matching official records.
  - `dob` (string): Date of birth formatted as `YYYY-MM-DD`.
  - `tax_id` (string): 10-char PAN (`[A-Z]{5}[0-9]{4}[A-Z]`) or 12-digit Aadhaar.
  - `phone_number` (optional string): Encrypted at rest using AES-GCM-256.
  - `email` (optional string): Encrypted at rest using AES-GCM-256.
  - `is_pep_or_sanctioned` (boolean): Flag for Politically Exposed Persons (triggers Four-Eyes review).

---

### Flow 3: AI Document Upload & Scanning

#### Step 3A: AI OCR Scan with Forensics
- **Endpoint:** `POST /api/v1/ocr/scan` (Form `multipart/form-data`)
- **Fields:**
  - `file`: Raw image (`.jpg`, `.png`, `.webp`) or `.pdf`.
  - `document_type`: `"PAN"`, `"AADHAAR"`, `"PASSPORT"`, `"DRIVING_LICENSE"`.
- **Response:**
  - AI extracted `full_name`, `dob`, `tax_id`.
  - Forensics flags: `tampering_detected` (Photoshop, Canva, GIMP), `aspect_ratio`.

#### Step 3B: Upload Document to Existing Case
- **Endpoint:** `POST /api/v1/applications/{application_id}/documents/upload`
- Automatically links uploaded document to the application and triggers antivirus and OCR analysis.

---

### Flow 4: Submit Case (DRAFT → SUBMITTED)

- **Endpoint:** `POST /api/v1/applications/{application_id}/submit`
- **Request Payload:**
```json
{
  "version": 1,
  "enable_qa_sampling": false
}
```
- **Prerequisite Rule:** Fails with `HTTP 400 Bad Request` if no document has been uploaded or verified via DigiLocker.

---

### Flow 5: Compliance Review & Four-Eyes Governance

- **Endpoint:** `POST /api/v1/applications/{application_id}/decisions`
- **Request Payload:**
```json
{
  "decision": "APPROVE",
  "reason": "Verified against Income Tax database and clear face match.",
  "reviewer_id": "rev-sarah-01",
  "version": 2
}
```
- **Governance Rules:**
  - **Maker-Checker:** Submitter cannot review their own application (`HTTP 403 Forbidden`).
  - **Four-Eyes:** If `risk_score >= 60` or applicant is flagged as PEP, the case transitions to `PENDING_SECOND_APPROVAL` requiring a second reviewer to sign off.
  - **Reason Length:** `reason` must be a substantive written justification of at least 10 characters.

---

### Flow 6: Real-Time AI Transaction Fraud Scoring

- **Endpoint:** `POST /fraud/score` (or `/api/v1/fraud/score`)
- **Request Payload:**
```json
{
  "transaction_id": "TXN1001",
  "amount": 15000,
  "transaction_hour": 2,
  "transaction_frequency": 8,
  "is_new_device": true,
  "is_new_location": true
}
```
- **Response Payload (`200 OK`):**
```json
{
  "transaction_id": "TXN1001",
  "fraud_score": 0.9699,
  "risk_level": "HIGH",
  "model_version": "v1",
  "assessment_id": "e4d12b7c-...",
  "risk_factors": [
    "Unrecognized new device combined with new location",
    "High transaction velocity (8 txns in window)",
    "Unusual off-hours transaction at hour 2:00",
    "Amount is 10.0x above baseline average"
  ]
}
```
- **Risk Thresholds:** `LOW` (`0.00–0.29`), `MEDIUM` (`0.30–0.69`), `HIGH` (`0.70–1.00`).
- **History Lookup:** `GET /fraud/assessments/{transaction_id}` retrieves persisted scores scoped by `X-Tenant-ID`.

---

## 4. TypeScript Client SDK Example

```typescript
import { FeonkKycClient } from '@feonk/kyc-frontend-integration-kit';

const client = new FeonkKycClient({
  baseUrl: 'http://localhost:8000',
  tenantId: 'tenant_fintech_alpha',
  bearerToken: 'YOUR_JWT_AUTH_TOKEN'
});

// 1. Direct Government DigiLocker OTP Verification
async function runDigiLockerKyc() {
  // Step A: Request OTP
  const otpSession = await client.requestDigiLockerOTP({
    aadhaar_number: '2003 1377 4043',
    phone_number: '+91 98765 44043',
    email: 'user@example.com'
  });
  console.log('OTP dispatched to:', otpSession.masked_target);

  // Step B: Verify OTP entered by citizen
  const result = await client.verifyDigiLockerOTP({
    session_id: otpSession.session_id,
    otp: '123456'
  });
  console.log('Verified citizen:', result.verified_demographics.full_name);
}

// 2. Standard Case Creation
async function createKycCase() {
  const application = await client.createApplication({
    customer_type: 'INDIVIDUAL',
    full_name: 'AARAV SHARMA',
    dob: '1992-04-10',
    tax_id: 'ABCDE1234F',
    phone_number: '+91 98765 44043',
    email: 'aarav.sharma@example.com'
  });
  console.log('Created Application ID:', application.id);
}

// 3. Real-Time Transaction Fraud Scoring
async function scoreTransaction() {
  const fraudResult = await client.scoreTransactionFraud({
    transaction_id: 'TXN1001',
    amount: 15000,
    transaction_hour: 2,
    transaction_frequency: 8,
    is_new_device: true,
    is_new_location: true
  });
  console.log(`Risk Level: ${fraudResult.risk_level} (${fraudResult.fraud_score})`);
}
```
