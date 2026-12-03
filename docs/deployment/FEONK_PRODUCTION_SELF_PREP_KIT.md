# FEONK Production Self-Preparation Kit

Use this kit to complete **every independently controllable production requirement** before paying for or onboarding external KYC vendors.

## 1. Quick Commands
1. **Generate all self-managed secrets** (writes gitignored `.env.production.secrets`, `chmod 0600`):
   ```bash
   python3 scripts/generate_prod_secrets.py
   ```
2. **Verify production readiness** (never prints secret values):
   ```bash
   python3 scripts/verify_prod_readiness.py --env .env.production.example --secrets .env.production.secrets
   ```

---

## 2. Infrastructure Provisioning Checklist (Self-Managed + Cloud Provider)
- [ ] Purchase domain (`api.yourdomain.com`) and configure TLS 1.3 (Let's Encrypt / ACM).
- [ ] Provision Managed PostgreSQL 16 with PITR WAL archiving -> set `POSTGRES_URL`.
- [ ] Provision Managed Redis (TLS) -> set `REDIS_URL`.
- [ ] Provision Kafka / MSK cluster -> set `KAFKA_BOOTSTRAP_SERVERS`.
- [ ] Create private encrypted S3 bucket + KMS key (`S3_KMS_KEY_ID`, `MINIO_ENDPOINT`, `MINIO_BUCKET`, `MINIO_SECURE=True`).
- [ ] Configure SMTP (Amazon SES / SendGrid) -> set `SMTP_*` and `COMPLIANCE_ALERT_EMAIL`.
- [ ] Deploy `>= 2` `feonk-api` replicas, workers (`ocr`, `verification`, `audit`), `feonk-clamav`, Prometheus/Grafana/Loki, and MLflow.

---

## 3. External Provider Credential Acquisition Tracker
*(All live integrations must be tested end-to-end against real provider endpoints once credentials arrive.)*

| Provider | Variables Needed | Acquisition / Approval Requirement | Status |
|---|---|---|---|
| **API Setu / DigiLocker** | `DIGILOCKER_CLIENT_ID`, `DIGILOCKER_CLIENT_SECRET`, allowlisted `DIGILOCKER_REDIRECT_URI` | MeitY/NeGD Requester onboarding + callback approval | `PENDING` |
| **Cashfree (PAN, Bank, GSTIN)** | `CASHFREE_APP_ID`, `CASHFREE_SECRET_KEY`, `CASHFREE_ENV=production` | Merchant KYB + production IP whitelist | `PENDING` |
| **Income Tax CPC 2.0 SOAP** | `INCOME_TAX_CLIENT_ID`, `INCOME_TAX_CLIENT_SECRET`, `INCOME_TAX_DSC_CERT_PATH` | Protean/ITD authorization + Class 3 DSC | `PENDING` |
| **AML / Sanctions Vendor** | `AML_PROVIDER_API_KEY` | Vendor commercial contract | `PENDING` |
| **Face-Match & Liveness Vendor** | `FACE_MATCH_API_URL`, `FACE_MATCH_API_KEY` | Vendor commercial contract | `PENDING` |

---

## 4. Legal & Compliance Documentation Checklist
*(Requires review by qualified Indian legal/compliance counsel before treating as legally certified.)*
- [ ] Draft and publish DPDP Act 2023 / DPDP Rules 2025 Privacy Policy.
- [ ] Designate Grievance Officer & publish contact details.
- [ ] Prepare customer Data Processing Agreements (DPAs) and subprocessor register.
- [ ] Document CERT-In 6-hour incident response procedure and 180-day log retention.
- [ ] Review PMLA / FIU-IND applicability with legal counsel based on FEONK's regulated vs. technology-provider status.
