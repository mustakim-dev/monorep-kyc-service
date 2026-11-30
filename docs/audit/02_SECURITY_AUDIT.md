# FEONK — Security Audit Report

**Audit Date:** 2026-11-30  
**Scope:** Authentication, Authorization, Multi-Tenancy, Cryptography, OWASP API Security Top 10, Audit Integrity, and Infrastructure Security.

---

## 1. Executive Summary of Findings

| Severity | Count | Summary |
|---|---|---|
| **CRITICAL** | 4 | Unauthenticated `test_token_` auth bypass in all environments; unverified `X-API-Key` secret parsing; unauthenticated/untenanted `/api/v1/digilocker/*` routes; wildcard CORS with `allow_credentials=True` |
| **HIGH** | 5 | Hardcoded default secrets in `config.py` & `docker-compose.yml`; Idempotency key omits HTTP method & path; Path traversal risk in `storage.py`; `FieldEncryptor` ignores key version on decrypt; Process-local reviewer locks |
| **MEDIUM** | 4 | No JWT revocation / refresh token / MFA; No rate limiting middleware in FastAPI; Anonymous Grafana viewer enabled in `docker-compose.yml`; Docker `feonk-minio` (`s3mock:9090`) port mismatch (`9000`) |
| **LOW** | 2 | No PostgreSQL Row-Level Security (RLS) defense-in-depth; Synchronous `verify-otp` accepts fallback `"123456"` regardless of session OTP |

---

## 2. Detailed Vulnerability Findings

### [SEC-CRIT-01] `test_token_` Authentication Bypass Active in All Environments
- **File:** `services/api/src/core/auth.py` (lines 105–114)
- **Defect:** Any request sending `Authorization: Bearer test_token_reviewer_1` is granted `REVIEWER` (or `API_CLIENT`) role plus `pii:decrypt`, `applications:read`, `applications:create`, `applications:decide` for any `X-Tenant-ID`, with **zero** `settings.FEONK_ENV == "development"` check.
- **Impact:** Complete authentication and authorization bypass in production, allowing any attacker to read/decrypt PII and approve/reject KYC applications across any tenant.
- **Remediation (P0):** Gate `test_token_` strictly behind `settings.FEONK_ENV == "development"` (or remove from runtime auth and issue signed test JWTs in tests).

### [SEC-CRIT-02] `X-API-Key` Secret Is Never Verified Against a Hash or Store
- **File:** `services/api/src/core/auth.py` (lines 117–132)
- **Defect:** `get_current_user` splits `X-API-Key` on `_` (`feonk_{mode}_{tenant_id}_{secret}`) and trusts `parts[2]` as `tenant_id` without checking `parts[3]` against any database table, hashed key store, or revocation status.
- **Impact:** Anyone who knows or guesses a `tenant_id` can forge `X-API-Key: feonk_live_<tenant_id>_anything` and authenticate as `service-account-<tenant_id>`.
- **Remediation (P0):** Add an `api_keys` table (storing `key_prefix`, `key_hash = SHA-256/HMAC`, `tenant_id`, `role`, `is_active`, `expires_at`, `revoked_at`) and validate every `X-API-Key` using constant-time hash comparison.

### [SEC-CRIT-03] Unauthenticated & Untenanted DigiLocker Endpoints
- **File:** `services/api/src/middleware/tenant.py` (line 26), `services/api/src/api/v1/digilocker.py`
- **Defect:** `/api/v1/digilocker` is exempted from `X-Tenant-ID` enforcement in `TenantIsolationMiddleware` (falling back to `"tenant_fintech_alpha"`), and `request-otp` / `verify-otp` have no `get_current_user` dependency.
- **Impact:** Unauthenticated callers can initiate sessions and overwrite `encrypted_full_name`, `encrypted_dob`, `encrypted_tax_id` on an `application_id` if they guess or know the UUID, or pollute `audit_logs` under `tenant_fintech_alpha`.
- **Remediation (P0):** Require authentication on `request-otp` and `verify-otp` (keeping only `/callback` public with strict HMAC state validation and erroring if state is invalid instead of falling back to `"tenant_fintech_alpha"`).

### [SEC-CRIT-04] Insecure CORS Policy (`allow_origins=["*"]` + `allow_credentials=True`)
- **File:** `services/api/src/main.py` (lines 157–162)
- **Defect:** Allows any origin with credentials enabled.
- **Remediation (P0):** Restrict `allow_origins` to an explicit `CORS_ALLOWED_ORIGINS` setting (defaulting to localhost in development).

### [SEC-HIGH-01] Default Cryptographic Secrets in Source Code
- **File:** `services/api/src/config.py` (lines 33–35)
- **Defect:** `PII_MASTER_KEY`, `AUDIT_HMAC_KEY`, and `JWT_SECRET` ship with hardcoded string defaults. If deployed with `FEONK_ENV=production` without overriding env vars, anyone reading the repo can forge JWTs, decrypt PII, and forge audit HMAC chains.
- **Remediation (P0):** Enforce startup validation in `config.py` / `main.py` that aborts startup (`RuntimeError`) if `FEONK_ENV == "production"` and default dev keys are active.

### [SEC-HIGH-02] Idempotency Middleware Cache Key Collision Across Endpoints
- **File:** `services/api/src/middleware/idempotency.py` (line 88)
- **Defect:** `cache_key = f"{tenant_id}:{idempotency_key}"` omits `request.method` and `request.url.path`.
- **Impact:** Reusing an `Idempotency-Key` across two different endpoints returns the cached response from the first endpoint.
- **Remediation (P0):** Include `f"{tenant_id}:{request.method}:{request.url.path}:{idempotency_key}"` and hash/compare request body digest.

### [SEC-HIGH-03] Path Traversal Risk in Local Storage Fallback
- **File:** `services/api/src/core/storage.py` (lines 23–33, 79–89)
- **Defect:** `build_object_key()` sanitizes `filename` (`replace("/", "_")`), but does not sanitize `tenant_id`, `application_id`, or `document_id`, nor does `save_bytes()` verify `os.path.realpath(file_path).startswith(os.path.realpath(base_dir))`.
- **Remediation (P0):** Reject `..` or path separators in all key components and enforce `realpath` containment in `save_bytes()`.

### [SEC-HIGH-04] `FieldEncryptor.decrypt()` Ignores Key Version Prefix
- **File:** `services/api/src/core/security.py` (lines 31–43)
- **Defect:** `decrypt()` unpacks `version, nonce_b64, ciphertext_b64 = parts` but never selects the key corresponding to `version`; it always uses `self.aesgcm`.
- **Remediation (P1):** Integrate `KeyRotationManager` into `encryptor` so `v1`, `v2`, etc. are decrypted seamlessly during rotation.

### [SEC-HIGH-05] In-Memory Reviewer Lock Manager & DigiLocker OTP Store
- **File:** `services/api/src/api/v1/reviews.py` (line 35), `services/api/src/api/v1/digilocker.py` (line 27)
- **Defect:** Locks and OTP sessions live in process-local Python dicts (`_locks`, `_OTP_SESSIONS`), breaking multi-worker/ECS horizontal scaling.
- **Remediation (P1):** Back locks and OTP sessions with Redis (with TTL).

### [SEC-MED-01] Missing Rate Limiting, JWT Revocation, Refresh Tokens & MFA
- **Defect:** No FastAPI rate-limiting middleware (brute force protection), no `jti` blocklist in Redis, no refresh token rotation, and no MFA for `REVIEWER` / `TENANT_ADMIN` roles.

### [SEC-MED-02] `/api/v1/ocr/scan` Bypasses `X-Tenant-ID` Check
- **File:** `services/api/src/middleware/tenant.py` (line 25)
- **Defect:** `/api/v1/ocr/scan` is listed in the exempt paths alongside `/health` and `/docs`.

---

## 3. Audit Chain & PII Sanitization Assessment
- **Audit Hash Chain (`audit.py`, `audit_verifier.py`):** Uses canonical JSON (`sort_keys=True, separators=(',', ':')`) + `HMAC-SHA256` with `hmac.compare_digest` and signed checkpoints. Verified by `test_audit_chain.py` and `test_audit_tamper_detection.py`.
- **PII Log Sanitizer (`logging_sanitizer.py`):** Verified by `test_logging_sanitizer.py` for PAN, Aadhaar, Bearer tokens, and secrets.
- **Multi-Tenant Isolation:** Application/Document/KYB/KYC/AML/Fraud queries filter by `tenant_id == claims.tenant_id`. However, PostgreSQL Row-Level Security (RLS) is not yet enabled at the DB layer.
