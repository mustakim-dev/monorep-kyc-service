# FEONK Fraud — Phase 0 Database Analysis

## Existing Reusable Tables (`services/api/src/models/entities.py`, Migrations `001`–`006`)
- `fraud_assessments` (stores `transaction_id`, `tenant_id`, `fraud_probability`, `risk_score`, `risk_level`, `model_version`, `triggered_rules`, `analyst_label`, `feedback_by`, `feedback_at`)
- `fraud_rules` (tenant-scoped configurable rules)
- `compliance_alerts` (case assignment, status transitions, resolution notes)
- `outbox_messages`, `audit_logs`, `webhook_endpoints`, `webhook_deliveries`

## Missing Tables for Phase 1 (Alembic Migration `007_fraud_intelligence_platform.py`)
1. `transaction_events` (raw incoming event + request hash + dedup unique key `(tenant_id, transaction_id)`)
2. `fraud_idempotency_records` (DB-backed idempotency durability)
3. `customer_behavior_profiles` & `device_profiles` (PostgreSQL source of truth for Redis rehydration)
4. `transaction_features` (immutable point-in-time feature snapshot per assessment)
5. `fraud_decision_reasons` (normalized rule/ML reasons per assessment)
6. `fraud_rule_versions` & `fraud_policy_versions` (versioned rule & policy precedence)
7. `fraud_cases` & `fraud_feedback` (separated investigation lifecycle & verified labels)
8. `fraud_model_deployments` & `fraud_model_evaluations` (champion/challenger/shadow & holdout metrics)
9. `fraud_outbox_events` & `fraud_audit_logs` (or reuse `outbox_messages` / `audit_logs` via typed topic/domain partitioning — migration `007` will add dedicated fraud tables where schema differs).

*Note: All monetary columns will use `Numeric(18, 4)`, all timestamps `DateTime(timezone=True)`, and PostgreSQL RLS policies will be generated in migration `007` (guarded cleanly when running local SQLite tests).*
