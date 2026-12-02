# FEONK Database Schema

**ORM Models:** `services/api/src/models/entities.py`  
**Migrations:** `alembic/versions/001_initial_schema.py` through `006_sprint5_alert_workflow.py`  
**Interactive Explorer:** `GET /db-docs`

## Verified 24 Tables
`api_keys`, `applications`, `audit_logs`, `beneficial_owners`, `compliance_alerts`, `customer_addresses`, `customer_consents`, `data_retention_policies`, `documents`, `entity_authorised_persons`, `entity_ownership_links`, `fraud_assessments`, `fraud_rules`, `legal_entities`, `outbox_messages`, `periodic_kyc_reviews`, `reviews`, `screening_cases`, `screening_matches`, `tenants`, `v_cip_sessions`, `verifications`, `webhook_deliveries`, `webhook_endpoints`.

## Integrity Controls
- Optimistic locking via `version` on `applications` and `reviews`.
- Tenant isolation via `tenant_id` indexed across domain tables.
- Restricted PII encrypted at rest using AES-256-GCM (`<version>:<nonce_b64>:<ciphertext_b64>`).
- Unique sequence constraint `(tenant_id, sequence_number)` on `audit_logs`.
