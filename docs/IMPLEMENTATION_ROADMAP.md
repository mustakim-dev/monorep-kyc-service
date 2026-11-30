# FEONK — Prioritized Implementation Roadmap

**Audit Date:** 2026-11-30  
**Branch Target:** `audit/feonk-production-readiness`

---

## P0 — Critical Security, Data Leakage & Regulatory Blockers

| ID | Module | Defect | Required Modification | Exact Source Files | DB Migration | Tests Required | Effort |
|---|---|---|---|---|---|---|---|
| **FEONK-P0-01** | Auth (`test_token_`) | `test_token_` accepted in all environments | Gate `test_token_` strictly to `settings.FEONK_ENV == "development"` | `services/api/src/core/auth.py` | No | Reject `test_token_` when `FEONK_ENV=production` | 1h |
| **FEONK-P0-02** | Auth (`X-API-Key`) | `X-API-Key` secret never verified against DB/hash | Add `api_keys` table (or cryptographic HMAC/SHA-256 verification) & validate key hash + active/revoked status | `services/api/src/models/entities.py`, `services/api/src/core/auth.py`, `alembic/versions/003_*.py` | Yes | Forged/revoked `X-API-Key` returns `401` | 4h |
| **FEONK-P0-03** | DigiLocker & Tenant Middleware | `/api/v1/digilocker/*` & `/api/v1/ocr/scan` bypass `X-Tenant-ID`; `request-otp`/`verify-otp` unauthenticated | Require `get_current_user` on `request-otp`/`verify-otp`; remove `/ocr/scan` & `/digilocker/request-otp`/`verify-otp` from tenant bypass; reject invalid OAuth `state` instead of defaulting tenant | `services/api/src/middleware/tenant.py`, `services/api/src/api/v1/digilocker.py` | No | Unauthenticated `digilocker` & spoofed `state` return `401`/`400` | 2h |
| **FEONK-P0-04** | Config & CORS | Hardcoded default secrets & `allow_origins=["*"]` with `allow_credentials=True` | Abort startup in `FEONK_ENV=production` if default keys are used; configure `CORS_ALLOWED_ORIGINS` | `services/api/src/config.py`, `services/api/src/main.py` | No | Startup guard unit test | 1h |
| **FEONK-P0-05** | Idempotency | Cache key omits HTTP method & path | Key by `f"{tenant_id}:{request.method}:{request.url.path}:{idempotency_key}"` | `services/api/src/middleware/idempotency.py` | No | Same key on two endpoints does not collide | 1h |
| **FEONK-P0-06** | Storage Security | Missing `get_bytes()`, path traversal check lacking in `save_bytes()` / `build_object_key()` | Sanitize all key segments, enforce `realpath` containment, add `get_bytes()` | `services/api/src/core/storage.py` | No | Path traversal payload raises `ValueError` | 2h |

---

## P1 — Core KYC Correctness, Authorization & Provider Reliability

| ID | Module | Defect | Required Modification | Exact Source Files | DB Migration | Tests Required | Effort |
|---|---|---|---|---|---|---|---|
| **FEONK-P1-01** | Encryption Rotation | `FieldEncryptor.decrypt()` ignores key version | Wire `KeyRotationManager` into `security.py` with `PII_KEY_RING` | `services/api/src/core/security.py`, `key_rotation.py` | No | Multi-version decrypt test | 3h |
| **FEONK-P1-02** | Distributed Locks & Sessions | `ReviewerLockManager` & `_OTP_SESSIONS` are process-local dicts | Back with Redis + TTL (memory fallback in dev/test) | `services/api/src/api/v1/reviews.py`, `digilocker.py` | No | Lock expiry & multi-instance consistency | 4h |
| **FEONK-P1-03** | Mock Transparency | `digilocker.py` & Aadhaar QR/XML return `is_government_authenticated=True` for mock vectors | Gate mock vectors behind `DIGILOCKER_PROVIDER_MODE=mock/sandbox`, set `execution_mode="mock"` explicitly, and fail closed in `live` without credentials | `services/api/src/api/v1/digilocker.py`, `core/providers.py` | No | Live mode without creds fails closed | 3h |
| **FEONK-P1-04** | DB Integrity | `reviews` lacks partial unique index on active decision; `audit_logs` seq race | Add partial unique index & row-level/advisory lock on audit seq | `models/entities.py`, `alembic/versions/003_*.py`, `applications.py` | Yes | Concurrent audit write & decision tests | 4h |
| **FEONK-P1-05** | Docker Compose | `s3mock:9090` vs `9000` mismatch; missing workers; anonymous Grafana | Fix port mapping, add verification & audit workers, disable Grafana anon auth | `docker-compose.yml` | No | `docker compose config` & health checks | 2h |

---

## P2 — AML, KYB, AI Governance & Operational Completeness
- **FEONK-P2-01:** Replace `SANDBOX_WATCHLIST_TRIGGERS` with pluggable Sanctions/PEP provider adapter (OFAC/UN/UAPA) + STR case export.
- **FEONK-P2-02:** Implement `ocr_worker.py` real storage byte retrieval + Tesseract execution instead of hardcoded sample strings; persist results in `verification_worker.py`.
- **FEONK-P2-03:** Add `POST /api/v1/fraud/assessments/{id}/feedback` for analyst false-positive/false-negative labeling & PSI drift report job.
- **FEONK-P2-04:** Add `tenants`, `webhook_endpoints`, `webhook_deliveries`, and `data_retention_policies` tables.

## P3 — AWS Production Deployment
- **FEONK-P3-01:** Author Terraform modules for VPC, ECS Fargate, RDS PostgreSQL Multi-AZ, ElastiCache, S3 SSE-KMS, KMS, Secrets Manager, ALB + WAF in `ap-south-1`.
- **FEONK-P3-02:** Migrate `storage.py` from local `./storage/` to `boto3` S3 `PutObject`/`GetObject` + S3 bucket policies.

## P4 — Global Expansion & Advanced Automation
- **FEONK-P4-01:** Multi-jurisdiction policy engine (`IN`, `US`, `GB`, `EU`, `SG`, `AE`) configuring BO thresholds, sanctions lists, and retention schedules per tenant.
