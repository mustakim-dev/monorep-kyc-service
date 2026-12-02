# FEONK — Production Performance Optimization & Security Hardening Report

**Date:** 2026-12-02  
**Branch:** `audit/feonk-production-readiness`

## 1. Existing Architecture & Defect Found During Load Testing
- **Defect Discovered & Fixed:** Running `25–500` concurrent KYCs against the same tenant exposed a race condition in `_append_audit_log` (`UNIQUE constraint failed: audit_logs.tenant_id, audit_logs.sequence_number`) and SQLite lock contention (`database is locked`).
- **Fixes Applied:**
  - `services/api/src/api/v1/applications.py`: Added `.with_for_update()` on `AuditLog` tail-row selection for PostgreSQL to serialize per-tenant `sequence_number` assignment atomically across concurrent workers.
  - `services/api/src/core/database.py` & `services/api/src/main.py`: Added SQLite `timeout=30` + `PRAGMA journal_mode=WAL` / `PRAGMA busy_timeout=30000` for local dev, PostgreSQL `pool_timeout=30`, `pool_recycle=1800`, and graceful `await engine.dispose()` on shutdown.
  - `services/api/src/core/outbox_relay.py`: Added `compute_backoff_with_jitter(...)` alongside existing `replay_dead_letters(...)`.
  - `services/api/src/core/providers.py`: Added `asyncio.Semaphore(25)` bounded concurrency and `execute_with_resilience(...)` (exponential backoff with jitter).

## 2. Actual Load-Test Results (`scripts/load_test.py`)
**Environment:** Local ASGI (`SQLite WAL` + `AES-256-GCM` + `HMAC-SHA256` + `Risk Engine` + `Tracking`), `RATE_LIMIT_ENABLED=False` for benchmark.  
**Single Tesseract 5.5 OCR Measurement:** `649.2 ms`

| Concurrent KYCs | Succeeded | Wall Time (s) | Throughput (KYC/s) | Avg (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Error Rate | Peak RSS (MB) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **1** | 1/1 | 0.063 | 16.0 | 62.4 | 62.4 | 62.4 | 62.4 | 0.00% | 117.7 |
| **25** | 25/25 | 0.510 | 49.0 | 251.2 | 234.6 | 399.5 | 508.5 | 0.00% | 127.8 |
| **100** | 100/100 | 1.433 | 69.8 | 1094.7 | 1086.3 | 1288.0 | 1429.9 | 0.00% | 143.3 |
| **250** | 250/250 | 3.783 | 66.1 | 3256.3 | 3320.9 | 3665.0 | 3714.5 | 0.00% | 164.0 |
| **500** | 500/500 | 8.616 | 58.0 | 7533.7 | 7671.2 | 8440.1 | 8474.1 | 0.00% | 197.4 |

*(Note: Production latency with live external APIs and PostgreSQL must be re-measured on the target cloud cluster.)*

## 3. Changed Files
- `services/api/src/api/v1/applications.py` — `with_for_update()` on `_append_audit_log` for PostgreSQL concurrency safety.
- `services/api/src/core/database.py` — SQLite `timeout=30`, PostgreSQL `pool_timeout=30` & `pool_recycle=1800`.
- `services/api/src/main.py` — SQLite WAL/busy_timeout pragmas & graceful `await engine.dispose()` on shutdown.
- `services/api/src/core/outbox_relay.py` — `compute_backoff_with_jitter(...)`.
- `services/api/src/core/providers.py` — `asyncio.Semaphore(25)` + `execute_with_resilience(...)`.
- `scripts/load_test.py` — Reproducible 1/25/100/250/500 concurrent KYC benchmark.

## 4. Remaining Gaps & Final Assessment
- **External Dependencies (`EXTERNAL DEPENDENCY`):** Live Cashfree, ITD CPC 2.0 SOAP (Class 3 DSC), MeitY/API Setu DigiLocker, AML, and Face-Match credentials.
- **Cloud Security & Infra (`PARTIAL` / `MISSING`):** Cloud KMS/HSM, user login/refresh/MFA (or external IdP), SaaS tenant/API-key/quota management APIs, DPDP DSR endpoints, live `feonk-clamav`, TLS/WAF, and managed PostgreSQL PITR + Kafka workers.
- **Decision:** **READY FOR INTERNAL STAGING / SANDBOX LOAD TESTING; NOT READY FOR LIVE COMMERCIAL LAUNCH** until `P0` external credentials and cloud infrastructure are provisioned.
