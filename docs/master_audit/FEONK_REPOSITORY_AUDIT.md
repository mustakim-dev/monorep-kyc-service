# FEONK Repository Audit

**Audit Date:** 2026-12-02

## Module Inventory
- **API & Routers (`services/api/src/api/v1/`):** `applications.py`, `documents.py`, `verifications.py`, `risk.py`, `reviews.py`, `ocr.py`, `digilocker.py`, `individual_kyc.py`, `business_kyb.py`, `aml_and_periodic.py`, `fraud.py`, `console.py`, `db_docs.py`, `health.py`, `router.py`
- **Core Services (`services/api/src/core/`):** `auth.py`, `security.py`, `key_rotation.py`, `audit.py`, `audit_verifier.py`, `logging_sanitizer.py`, `ocr_engine.py`, `forensics.py`, `validation_rules.py`, `providers.py`, `risk_engine.py`, `state_engine.py`, `storage.py`, `virus_scanner.py`, `outbox.py`, `outbox_relay.py`, `notification_dispatcher.py`, `webhooks.py`, `metrics.py`, `database.py`
- **KYB & UBO (`services/api/src/kyb/`):** `bo_engine.py`, `enums.py`, `jurisdiction_policies.py`, `validators.py`
- **Middleware (`services/api/src/middleware/`):** `tenant.py`, `idempotency.py`, `logging.py`
- **Workers (`services/workers/src/`):** `ocr_worker.py`, `verification_worker.py`, `audit_worker.py`
- **ML & MLOps (`ml/`, `scripts/`):** `ml/data/generator.py`, `ml/training/train.py`, `ml/training/retrain_and_promote.py`, `ml/evaluation/evaluate.py`, `scripts/run_retraining.sh`, `scripts/backup_restore.py`

## Verified Observations
- No duplicate competing routers or broken imports exist.
- `IdempotencyMiddleware` supports Redis with automatic in-memory fallback (`services/api/src/middleware/idempotency.py`).
- `/health` and `/ready` are split and dependency-aware (`services/api/src/api/v1/health.py`).
