# FEONK — Executed Test Suite Results

**Audit Date:** 2026-11-30  
**Environment:** macOS (darwin), Python 3.10.13, pytest 8.4.2, SQLite async test database (`conftest.py`)

---

## 1. Executed Command & Observed Result

```bash
python3 -m pytest tests -q
```

- **Exit Code:** `0`
- **Observed Summary (after P0 security fixes):** `126 passed, 10 warnings in 8.22s` (120 baseline + 6 new P0 security regression tests in `tests/unit/test_p0_security_fixes.py`)
- **Skipped:** `0`
- **Failed:** `0`

---

## 2. Breakdown by Test Suite

| Suite | File(s) | Observed Result | Notes |
|---|---|---|---|
| **API Tests** | `tests/api/test_aml_and_periodic_phase_c.py`, `test_business_kyb_api.py`, `test_fraud_api.py`, `test_individual_kyc_phase_b.py` | All passed | Uses `httpx.AsyncClient` / `TestClient` against SQLite |
| **Concurrency Tests** | `tests/concurrency/test_decision_concurrency.py` | All passed | Tests simultaneous reviewer decision race & lock collision |
| **Integration Tests** | `tests/integration/test_full_lifecycle.py` | All passed | Tests end-to-end KYC lifecycle in sandbox/mock mode |
| **ML Tests** | `tests/ml/test_fraud_training.py` | All passed | Tests reproducible ML training pipeline on synthetic data |
| **Unit Tests** | 18 files in `tests/unit/` | All passed | Covers audit chain, auth/RBAC, cross-tenant, DigiLocker mock, document pipeline, forensics, fraud features/model, health/db-docs, KYB validators, logging sanitizer, OCR, governance, outbox relay, providers/circuit breaker, risk engine, encryption, state engine, validation rules |

---

## 3. Identified Test Coverage Gaps (To Be Added in Phase 12)

1. **Tenant A cannot access Tenant B records via API endpoints** (cross-tenant IDOR test on `GET /applications/{id}`, `GET /documents`, `POST /kyc/{id}/consents`, `GET /api/v1/fraud/assessments/{txn_id}`).
2. **JWT Expiry & Forgery at HTTP Boundary** (end-to-end HTTP 401 test, not just unit method).
3. **`test_token_` rejected in non-development mode** (`FEONK_ENV=production`).
4. **Invalid / Forged `X-API-Key` rejected** (requiring valid hashed key in DB).
5. **Idempotency key isolation across different HTTP methods & paths**.
6. **Path traversal blocked in `storage_service.build_object_key` / `save_bytes`**.
7. **Fraud model invalid input (`422`) and checksum mismatch (`503`)** (partially covered in `test_fraud_api.py` and `test_fraud_model.py`).
8. **PostgreSQL Alembic migration verification (`001` + `002`)** against live PostgreSQL.
