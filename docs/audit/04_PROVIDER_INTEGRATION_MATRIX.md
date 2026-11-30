# FEONK — Provider Integration Matrix

**Audit Date:** 2026-11-30  
**Primary Source:** `services/api/src/core/providers.py`, `services/api/src/api/v1/digilocker.py`, `services/api/src/api/v1/aml_and_periodic.py`, `services/api/src/api/v1/individual_kyc.py`

---

## 1. Provider Integration Matrix

| Provider / Gateway | Purpose | Adapter File | Mock / Sandbox Status | Live Status | Auth Mechanism | Retries / Circuit Breaker | Timeout | Dedup / Idempotency | Authorization / Contractual Dependency |
|---|---|---|---|---|---|---|---|---|---|
| **Cashfree PAN Sync** (`CashfreePanProvider`) | Individual/Business PAN validity & registered name match | `providers.py` | **Implemented** (deterministic sandbox) | **HTTP client implemented** (`CASHFREE_APP_ID` + `CASHFREE_SECRET_KEY` required; not live-tested) | `x-client-id` + `x-client-secret` headers | `CircuitBreaker(threshold=3, timeout=5s)` | `8.0s` (`httpx`) | SHA-256 in-memory `_dedup_cache` | Commercial contract with Cashfree Verification Suite |
| **Surepass PAN NSDL** (`PanVerificationProvider`) | Comprehensive PAN verification via GSP | `providers.py` | **Implemented** (sandbox) | **HTTP client implemented** (`PAN_PROVIDER_API_KEY` required; not live-tested) | `Authorization: Bearer <key>` | `CircuitBreaker` | `10.0s` (`httpx`) | SHA-256 in-memory `_dedup_cache` | Commercial contract with Surepass / licensed GSP |
| **Income Tax Dept CPC 2.0 SOAP (Service ID 10001)** (`IncomeTaxDeptSoapPanProvider`) | Official ITD field-level Y/N PAN, Name, DOB match | `providers.py` | **Implemented** (sandbox simulation) | **NOT IMPLEMENTED** (`if self.mode in ["uat", "production"]: pass`) | WS-Security 1.1 UsernameToken + 180s Timestamp + Class 3 DSC | `CircuitBreaker` | None (live block is `pass`) | SHA-256 in-memory `_dedup_cache` | Protean/NSDL/ITD External Agency registration + Class 3 DSC + IP whitelisting |
| **Direct DigiLocker (MeitY / MeriPehchan)** | Citizen OAuth2 PKCE + e-Aadhaar XML retrieval | `digilocker.py`, `AadhaarDigiLockerProvider` | **MOCK ONLY** (hardcoded OTP `123456` & hardcoded citizen demographics) | **NOT IMPLEMENTED** (no token exchange or XML fetch HTTP calls) | OAuth 2.0 + PKCE (S256) | None | N/A | None | API Setu / NeGD Requester onboarding + signed agreement + Client ID/Secret |
| **UIDAI Aadhaar Secure QR** (`AadhaarSecureQRProvider`) | Offline RSA-2048 QR verification | `providers.py` | **MOCK ONLY** (always returns `digital_signature_valid: True`) | **NOT IMPLEMENTED** (no QR binary decompression or UIDAI Root CA RSA-2048 signature verification) | Offline UIDAI public cert | `CircuitBreaker` | N/A | None | UIDAI OVSE compliance + UIDAI public key bundle |
| **UIDAI Aadhaar Offline XML** (`AadhaarOfflineXMLProvider`) | Offline ZIP/XML e-KYC verification | `providers.py` | **MOCK ONLY** (always returns `xml_signature_valid: True`) | **NOT IMPLEMENTED** (no ZIP/share-phrase extraction or XMLDSig verification) | Offline UIDAI public cert | `CircuitBreaker` | N/A | None | UIDAI OVSE compliance |
| **CKYCR (CERSAI)** | Central KYC identifier lookup/upload | `individual_kyc.py` (`/verify/ckyc`) | **MOCK ONLY** (returns `CKYC-SANDBOX-10002938471234` after consent check) | **NOT IMPLEMENTED** | CERSAI FI Code + Digital Certificate + IP whitelist | None | N/A | None | PMLA Reporting Entity registration with CERSAI (`ckycindia.in`) |
| **GSTN / MCA (CIN/LLPIN)** | Business entity registry verification | `business_kyb.py`, `kyb/validators.py` | **Syntax/Checksum Only** (regex + GSTIN-embedded PAN check) | **NOT IMPLEMENTED** | GSP / MCA API credentials | None | N/A | None | Authorized GSP / MCA V3 API partner |
| **AML / PEP / Sanctions** | Watchlist & adverse media screening | `aml_and_periodic.py` | **MOCK ONLY** (3 hardcoded keywords: `DAWOOD`, `OSAMA`, `PEP_MINISTER`) | **NOT IMPLEMENTED** | Provider API key | None | N/A | None | Commercial license (e.g., Refinitiv, LexisNexis, ComplyAdvantage, Dow Jones) |
| **Bank Account / Penny Drop & Payment Partners** | Account ownership & payment rails | None | **MISSING** | **MISSING** | N/A | N/A | N/A | N/A | NPCI / Sponsor Bank / PA-PG authorization |

---

## 2. Critical Provider Findings

1. **No live government or commercial provider credentials are configured** in `.env` or tested against live endpoints.
2. **Misleading Mock Responses:** `digilocker.py` (`verify-otp`) returns `is_government_authenticated: True` and `uidai_signature_valid: True` for hardcoded mock data. Similarly, `AadhaarSecureQRProvider` and `AadhaarOfflineXMLProvider` return `digital_signature_valid: True` without verifying any RSA signature.
3. **In-Memory Dedup & Circuit Breakers:** `_dedup_cache` and `CircuitBreaker` state are process-local (`providers.py`), not shared across replicas via Redis.
4. **No Webhook Receiver Endpoints:** Outbound webhook signing exists (`webhooks.py`), but there are no inbound provider webhook handlers (e.g., for async V-CIP or penny-drop callbacks).
