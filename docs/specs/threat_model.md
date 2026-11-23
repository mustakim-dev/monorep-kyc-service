# FEONK KYC — Threat Model & Security Architecture (Phase 0)

## 1. Overview & Trust Boundaries
The FEONK KYC platform enforces strict tenant boundaries, zero-trust cryptographic audit trails, and defense-in-depth isolation across API, storage, and worker execution.

### Trust Zones
1. **Untrusted Zone:** External callers, client browsers, third-party webhook receivers.
2. **Perimeter Zone (API Gateway & Ingress):** TLS termination, tenant resolution, rate limiting, and request sanitization.
3. **Application Core (FastAPI Services):** Multi-tenant contextual execution, optimistic concurrency validation, and outbox event dispatch.
4. **Data & Storage Zone (PostgreSQL, Redis, MinIO):** Encrypted database rows (AES-GCM-256 for PII), private presigned object access, segregated tenant prefixes.
5. **Worker Execution Zone (OCR & Verification Workers):** Decoupled async job processing with sandbox provider mocks and circuit-breaker protected external gateways.

---

## 2. Threat Analysis (STRIDE Matrix)

| Threat Category | Potential Attack Vector | FEONK Mitigation |
|---|---|---|
| **Spoofing** | Forged Tenant ID or User Identity | Cryptographically signed JWT tokens with strict tenant ID extraction in middleware; caller cannot override `tenant_id`. |
| **Tampering** | Modification of KYC application state or audit logs | Row-level `version` column with optimistic locking; HMAC-SHA256 audit hash chain with periodic signed checkpoints. |
| **Repudiation** | Reviewer denies approving/rejecting a submission | Immutable audit records capturing reviewer ID, timestamp, IP, decision reason, and cryptographic state digest. |
| **Information Disclosure** | Leakage of Aadhaar, PAN, SSN or ID numbers in DB or logs | AES-GCM-256 field-level envelope encryption; log and trace scrubbers filtering sensitive patterns. |
| **Denial of Service** | Flooding verification endpoints or heavy OCR extraction | Resource-aware Docker profiles; sequential OCR escalation; request rate limiting; circuit breakers on providers. |
| **Elevation of Privilege** | Cross-tenant traversal (Tenant A accessing Tenant B's data) | Tenant ID enforced in every repository query and storage prefix; automated cross-tenant penetration test suite. |

---

## 3. Security Boundary Guarantees
- **Tenant Isolation:** Every SQL query explicitly scopes to `tenant_id`. Storage paths in MinIO follow `tenants/{tenant_id}/applications/{app_id}/{doc_id}` with strict presigned URL policies.
- **Audit Tamper Evident Chain:** `H_n = HMAC-SHA256(H_{n-1} || timestamp || event_data || tenant_id)`. Any insertion, deletion, or modification invalidates the chain.
