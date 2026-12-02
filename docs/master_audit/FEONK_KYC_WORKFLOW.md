# FEONK KYC Workflow

**Primary Modules:** `services/api/src/api/v1/applications.py`, `documents.py`, `verifications.py`, `individual_kyc.py`, `digilocker.py`, `risk.py`, `reviews.py`

## End-to-End Flow
1. **Create (`DRAFT` / Pending):** `POST /api/v1/applications` encrypts PII with AES-256-GCM and writes `APPLICATION_CREATED` to the HMAC-SHA256 audit chain.
2. **Documents & OCR:** `POST /api/v1/applications/{id}/documents/upload` computes SHA-256, scans via `virus_scanner`, runs `forensics_engine` and `ocr_engine`.
3. **Identity & Retailer Checks:**
   - DigiLocker OAuth 2.0 PKCE (`/authorize` -> `/callback`) or sandbox OTP (`/request-otp` -> `/verify-otp`).
   - PAN (`CASHFREE` / `INCOME_TAX_SOAP`), Bank Penny-Drop (`/verify/bank-account`), GSTIN (`/verify/gstin`), Shop CPV (`/verify/shop-cpv`), Face/Liveness (`/verify/face-liveness`).
4. **Risk & Tracking:** `GET .../tracking` surfaces `overall_state`, `failed_step`, `failure_reason`, and `next_pending_step`.
5. **Finalize or Review:** `POST .../finalize` approves clean low/medium risk cases, rejects tampered/provider-failed cases, or routes high-risk/PEP cases to `IN_REVIEW` (Four-Eyes dual approval).
