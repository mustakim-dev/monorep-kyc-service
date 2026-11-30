# FEONK PostgreSQL Database Design & Data Retention Blueprint

## 1. Overview (17 Normalized Tables)
All tables are defined in [`services/api/src/models/entities.py`](../services/api/src/models/entities.py) and managed via Alembic migrations (`001_initial_schema.py` + `002_kyb_aml_fraud_rbi_tables.py`).

Every table enforces `tenant_id` indexing for multi-tenant isolation and UTC timestamps (`DateTime(timezone=True)`).

## 2. Table Catalog

| Domain | Tables | Key Fields & Security |
| :--- | :--- | :--- |
| **Core KYC** | `applications`, `documents`, `verifications`, `reviews` | `version` optimistic locking, AES-256-GCM encrypted PII, SHA-256 file hashes, immutable reviewer justifications |
| **Business KYB** | `legal_entities`, `entity_authorised_persons`, `beneficial_owners`, `entity_ownership_links` | Encrypted PAN/CIN/LLPIN/GSTIN/Udyam, multi-layer BO graph, RBI 10%/15% thresholds |
| **Individual & DPDP** | `customer_addresses`, `customer_consents`, `v_cip_sessions` | Indian 6-digit PIN, consent `notice_version` + `withdrawn_at`, V-CIP liveness & geo flags |
| **AML & Monitoring** | `screening_cases`, `screening_matches`, `periodic_kyc_reviews` | Watchlist disposition (`FALSE_POSITIVE` / `CONFIRMED_SANCTIONS`), RBI 2/8/10-year intervals |
| **AI Fraud Engine** | `fraud_assessments` | `ix_fraud_tenant_txn(tenant_id, transaction_id)`, `fraud_score`, `risk_level`, `model_version`, `latency_ms` |
| **Audit & Outbox Logs** | `audit_logs`, `outbox_messages` | HMAC-SHA256 hash chain (`uq_tenant_sequence`), signed checkpoints, `.dlq` outbox recovery |

## 3. Data Retention & Privacy Rules
- **Stored Encrypted (PMLA 5-Year Minimum):** Identity attributes and verification evidence are encrypted via AES-256-GCM and retained $\ge 5$ years per PMLA Rules, 2005.
- **Temporary Zero-Retention:** Raw Aadhaar e-KYC XML, 4-char share phrases, and DigiLocker OTP sessions (600s TTL) are wiped immediately after verification.
- **Forbidden from Storage/Logs:** Raw Aadhaar biometrics, raw PAN/Aadhaar/JWTs in stdout logs or Prometheus metrics (enforced by `PIISanitizer`).
