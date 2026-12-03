# FEONK Fraud — Phase 0 Security Analysis

## Existing Controls Verified
- JWT auth + RBAC (`require_permission`) + DB-verified API keys (`core/auth.py`)
- Tenant isolation (`TenantIsolationMiddleware` + DB `tenant_id` filters)
- Redis/memory `IdempotencyMiddleware` & `RateLimitMiddleware`
- AES-256-GCM PII encryption (`core/security.py`), PII log sanitizer (`core/logging_sanitizer.py`)
- Outbound webhook HMAC-SHA256 signing + SSRF IP blocklist (`core/webhooks.py`)
- Model artifact SHA-256 checksum verification (`model_registry.py`)

## Hardening Needed for Fraud Platform
- **Request Hash Verification:** `fraud_idempotency_records` must store `request_sha256` so reusing an `Idempotency-Key` with a *different* payload returns `409 Conflict`.
- **PostgreSQL RLS:** Add Row-Level Security policies for tenant-scoped fraud tables in PostgreSQL migration `007`.
- **No Silent Zeroing:** Ensure `PredictionFailedError` / `ModelNotLoadedError` surfaces `ERROR` / `PENDING` decision status rather than `0.0` fraud probability.
- **Separation of ML vs. Legal Fraud:** Keep ML risk (`APPROVE`/`REVIEW`/`DECLINE`) strictly separate from formal fraud classification in `fraud_cases` / `fraud_feedback`.
