# FEONK — India Regulatory & Government Compliance Gap Analysis

**Audit Date:** 2026-11-30  
**Scope:** RBI Master Direction – KYC (2016, as amended), PMLA 2002 & PML Rules 2005, UIDAI / Aadhaar Act 2016, DigiLocker (MeitY/NeGD), CERSAI/CKYCR, FIU-IND, DPDP Act 2023 & Rules, CERT-In Directions 2022.

> **Legal Qualification:** FEONK is a **B2B Technology Service Provider (TSP)**, not an RBI-regulated bank/NBFC. Regulated Entity (RE) statutory duties (such as FIU-IND STR/CTR filing, CERSAI FI registration, and RBI outsourcing governance) legally attach to FEONK's regulated financial institution partners, while FEONK must provide compliant technical controls, contractual DPDP Data Processor / Fiduciary safeguards, and authorized API integrations.

---

## 1. Applicability & Authorization Model

1. **FEONK as Technology Service Provider (TSP):** Requires RBI IT Outsourcing & Cyber Security contractual compliance with partner REs, CERT-In 180-day log retention & 6-hour incident reporting readiness, and DPDP security safeguards.
2. **Partner Regulated Entity (Bank / NBFC / PA):** Must hold RBI license/authorization, CERSAI FI Code for CKYCR, FIU-IND registration + Principal Officer, and RBI V-CIP infrastructure/audit sign-off.
3. **Direct Government / Registry Integrations Requiring Separate Onboarding:**
   - **DigiLocker:** Requester registration & signed agreement on `partners.apisetu.gov.in` (MeitY/NeGD).
   - **UIDAI:** AUA/KUA (or Sub-AUA) onboarding for online e-KYC, or OVSE compliance for Aadhaar Offline QR/XML.
   - **ITD PAN (CPC 2.0 Service ID 10001):** External Agency registration + Class 3 DSC + IP whitelisting (or licensed GSP like Cashfree/Surepass).
   - **FEONK currently holds NO verified government/regulator approvals or live production credentials.**

---

## 2. Regulatory Gap Matrix

| Requirement | Official Authority & Source | Applicable Entity | FEONK Implementation | Gap | Required Action |
|---|---|---|---|---|---|
| **Customer Due Diligence (CDD) & OVD Eligibility** | RBI Master Direction – KYC, 2016 ([rbi.org.in](https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11566)) | Partner RE (TSP provides workflow) | OVD-vs-TaxID matrix in `kyb/validators.py`; `Application` & `Document` models | PAN/OVD separation enforced in matrix, but `applications` creation doesn't block non-OVD for address proof automatically | Enforce document-purpose matrix at `POST /documents/upload` and `POST /submit` |
| **Beneficial Ownership (10% / 15% & SMO)** | PMLA / PML Rules 2005 & RBI KYC Master Direction ([rbi.org.in](https://www.rbi.org.in)) | Partner RE (TSP computes graph) | `LegalEntity`, `BeneficialOwner`, `EntityOwnershipLink`, `bo_engine.py` | Graph traversal & cycle detection work; no live MCA/CIN/DIN registry check | Integrate licensed MCA/GSP API for live director/UBO cross-check |
| **Periodic KYC Updation (2 / 8 / 10 years)** | RBI Master Direction – KYC ([rbi.org.in](https://www.rbi.org.in)) | Partner RE (TSP schedules) | `PeriodicKycReview` & `aml_and_periodic.py` | Manual API trigger works; no automated cron/Celery scheduler generating due notices | Add periodic background scheduler job for due reviews & notices |
| **V-CIP (Live Audio-Visual, Geo-tag in India, Concurrent Audit)** | RBI Master Direction – KYC ([rbi.org.in](https://www.rbi.org.in)) | Partner RE (TSP provides platform) | `VcipSession` (`geo_lat`, `geo_lon`, `in_india`, `recording_reference`) | No live WebRTC video, no server-side IP/GPS geo-fencing verification, no liveness/face-match ML, trusts client boolean | Integrate WebRTC + server-side geo-verification + liveness/face-match or certified V-CIP partner |
| **PMLA 5-Year Record Retention** | PMLA 2002 Section 12(3)-(4) ([fiuindia.gov.in](https://fiuindia.gov.in)) | Partner RE | `audit_logs` & `applications` stored indefinitely | No formal retention policy table, legal hold flag, or automated 5-year post-closure lifecycle | Add `data_retention_policies` & `closed_at` / `retention_expires_at` |
| **FIU-IND STR / CTR Reporting & Anti-Tipping-Off** | PMLA 2002 Sec 12 & FIU-IND ([fiuindia.gov.in](https://fiuindia.gov.in)) | Partner RE (Principal Officer) | Anti-tipping-off RBAC in `aml_and_periodic.py` | No STR/CTR XML/FINnet export, no Principal Officer workflow, watchlist is 3 hardcoded keywords | Integrate real sanctions/PEP provider + STR case export |
| **Aadhaar Offline Verification & Storage Restrictions** | Aadhaar Act 2016 Sec 8A; Aadhaar (Auth & Offline Verification) Regs 2021 ([uidai.gov.in](https://www.uidai.gov.in)) | RE / OVSE | `AadhaarSecureQRProvider`, `AadhaarOfflineXMLProvider` | Providers are mocked (`digital_signature_valid=True` without RSA verification); `digilocker.py` encrypts full Aadhaar number in `encrypted_tax_id` | Implement real UIDAI RSA-2048 XMLDSig/QR verification; store masked/reference ID only |
| **DigiLocker OAuth 2.0 / MeriPehchan** | MeitY / NeGD API Setu ([apisetu.gov.in](https://apisetu.gov.in)) | Requester Partner | `digilocker.py` PKCE URL builder | `/callback` & `/verify-otp` are mocked with hardcoded citizen & OTP `123456` | Implement real token exchange & XML fetch once Requester credentials are issued; clearly label mock mode |
| **CKYCR Upload / Search / Download** | CERSAI ([ckycindia.in](https://www.ckycindia.in)) | Reporting Entity | Consent-gated `/verify/ckyc` | Returns `CKYC-SANDBOX-10002938471234`; no CERSAI SFTP/API client or 150-200 DPI image packaging | Implement CERSAI adapter for RE partner's FI Code |
| **DPDP Act 2023 & Rules (Consent, Withdrawal, Breach Notice)** | MeitY ([meity.gov.in](https://www.meity.gov.in)) | Data Fiduciary (RE) / Processor (FEONK) | `CustomerConsent` capture & withdrawal + PMLA retention note | No automated erasure workflow for non-statutory optional data; no DPBI 72-hr breach workflow | Add consent-scoped erasure & breach notification runbook |
| **CERT-In Directions (6-hr Report, 180-day Logs, NTP Sync)** | CERT-In No. 20(3)/2022 ([cert-in.org.in](https://www.cert-in.org.in)) | Body Corporate / Service Provider in India | Loki/Promtail + `audit_logs` | No documented 180-day immutable S3/Loki retention policy in India region, no NIC/NPL NTP enforcement | Configure 180-day S3/CloudWatch retention in `ap-south-1` & NTP sync |
