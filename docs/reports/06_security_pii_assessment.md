# Production Readiness Artifact 6: Security & PII Assessment

## 1. Sensitive Data Classification
- Tier 1 Restricted-PII (Aadhaar, PAN, SSN, Legal Name, DOB) is encrypted at rest using AES-GCM-256 before writing to PostgreSQL.
- Storage format: `v<version>:<nonce_b64>:<ciphertext_b64>`.

## 2. Key Separation & Rotation
- Application encryption keys, document storage credentials, and DB credentials are separated.
- Tested zero-downtime key rotation (`KeyRotationManager`) re-encrypting `v1` to `v2` keys seamlessly.

## 3. Purpose-Based Access Auditing
- Raw PII decryption (`GET /api/v1/applications/{id}/pii?purpose=...`) mandates business justification and automatically generates an audit record.
- Log sanitizers filter out PAN, Aadhaar, and identity attributes from stdout and metrics.
