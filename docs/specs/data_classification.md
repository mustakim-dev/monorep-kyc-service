# FEONK KYC — Data Classification & PII Protection (Phase 0)

## 1. Data Classification Hierarchy

All data handled by FEONK KYC is classified into four distinct levels:

| Tier | Classification | Description | Handling & Storage Policy |
|---|---|---|---|
| **Tier 1** | **Restricted-PII** | Aadhaar, PAN, SSN, Passport Number, National ID, Full Legal Name, DOB, Biometrics | AES-GCM-256 field-level encrypted at rest; separate KMS key; never logged or traced; audited access with logged business justification (`purpose`). |
| **Tier 2** | **Confidential** | Document images, risk scores, reviewer justifications, provider response payloads | S3/MinIO server-side encryption; time-limited presigned URLs (max 15 mins); role-based access. |
| **Tier 3** | **Internal** | Application status, workflow state machine transitions, tenant metadata, outbox records | Standard PostgreSQL storage; database access restricted to service accounts. |
| **Tier 4** | **Public** | OpenAPI documentation, public configuration endpoints, service health metrics | Openly accessible over TLS without sensitive metadata. |

---

## 2. Key Management & Rotation
- **Key Separation:** Application secrets (`SECRET_KEY`) are decoupled from data encryption keys (`FEONK_PII_KEY_V1`).
- **Key Versioning:** Encrypted fields store payload format: `v1:<nonce_b64>:<ciphertext_b64>:<tag_b64>`.
- **Rotation Support:** System decrypts using versioned key ID and re-encrypts with active key ID during maintenance/rotation cycles.
