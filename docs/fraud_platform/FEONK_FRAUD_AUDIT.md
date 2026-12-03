# FEONK Fraud Platform — Phase 0 Repository Audit

**Date:** 2026-12-03  
**Existing Test Baseline:** `22 passed in 5.58s` (`test_fraud_api.py`, `test_fraud_training.py`, `test_fraud_features.py`, `test_fraud_model.py`); full repo suite `158 passed`.

## Existing vs. Target Architecture

| Domain | Existing in FEONK | Target Requirement (Phases 1–13) | Gap |
|---|---|---|---|
| **API & Auth** | `POST /fraud/score` + `/api/v1/fraud/*` (`score`, `model/info`, `promote`, `rollback`, `assessments`, `feedback`, `rules`, `alerts`, `webhooks`) | Add `/api/v1/fraud/cases*`, `/rules/{id}/simulate`, `/models`, `/transactions/{id}/assessments`, `/health/live`, `/health/ready` | Missing endpoints / aliases |
| **Database** | `fraud_assessments`, `fraud_rules`, `compliance_alerts`, `webhook_endpoints`, `webhook_deliveries`, `outbox_messages`, `audit_logs` | Extend with `transaction_events`, `fraud_idempotency_records`, `customer_behavior_profiles`, `device_profiles`, `transaction_features`, `fraud_decision_reasons`, `fraud_rule_versions`, `fraud_policy_versions`, `fraud_cases`, `fraud_feedback`, `fraud_model_deployments`, `fraud_model_evaluations`, `fraud_outbox_events`, `fraud_audit_logs` | New Alembic migration `007` needed |
| **Redis Feature Engine** | `IdempotencyMiddleware` + `RateLimitMiddleware` use Redis with memory fallback | Atomic Lua-scripted tenant-scoped rolling counters (`5m`, `1h`, `24h`, amounts, failed attempts, device/IP activity) + PG rehydration | Missing Lua feature engine |
| **ML & Inference** | `scikit-learn 1.7.2` RandomForest (11 features), SHA-256 verified `FraudModelRegistry`, startup preload, `promote`/`rollback` | Compare Logistic Regression, Random Forest, LightGBM, XGBoost via chronological holdout + calibration + shadow inference (`lightgbm`, `xgboost`, `mlflow` not yet installed in local venv) | Install/compare 4 models + shadow inference |
| **Rules & Decisions** | `rule_engine.py` + `fraud_rules` + `RiskLevel` (`LOW`/`MEDIUM`/`HIGH`) | Versioned rules, explicit `APPROVE / REVIEW / DECLINE / PENDING / ERROR` outcomes, policy precedence, simulation | Extend `rule_engine.py` |
| **Admin UI** | 4-tab `/console` (includes Fraud Scoring, Rules, Alerts) | 11-view Fraud Admin UI + Playwright E2E tests (`playwright` is installed) | Extend UI + Playwright suite |
