# FEONK — Database & Architecture Audit

**Audit Date:** 2026-11-30  
**ORM Source:** `services/api/src/models/entities.py` (17 tables)  
**Migrations:** `alembic/versions/001_initial_schema.py`, `alembic/versions/002_kyb_aml_fraud_rbi_tables.py`

---

## 1. Existing Schema Inventory (17 Tables)

| # | Table | Primary Key | Tenant Scoped (`tenant_id`) | Optimistic Lock (`version`) | Foreign Keys | Key Constraints & Indexes |
|---|---|---|---|---|---|---|
| 1 | `applications` | `id` (UUID str 36) | Yes (`ix_applications_tenant_id`) | Yes (`version`) | None | `ix_applications_tenant_status (tenant_id, status)` |
| 2 | `documents` | `id` (UUID str 36) | Yes | No | `application_id -> applications.id (CASCADE)` | Index on `tenant_id` |
| 3 | `verifications` | `id` (UUID str 36) | Yes | No | `application_id -> applications.id (CASCADE)` | Index on `tenant_id` |
| 4 | `reviews` | `id` (UUID str 36) | Yes | No (`version_at_decision`) | `application_id -> applications.id (CASCADE)` | `ix_reviews_application_id` |
| 5 | `audit_logs` | `id` (UUID str 36) | Yes | No (`sequence_number`) | None | `uq_tenant_sequence (tenant_id, sequence_number)`, `ix_audit_hash (tenant_id, event_hash)` |
| 6 | `outbox_messages` | `id` (UUID str 36) | Yes | No (`retry_count`) | None | Index on `tenant_id` |
| 7 | `fraud_assessments` | `id` (UUID str 36) | Yes | No | None | `ix_fraud_tenant_txn (tenant_id, transaction_id)` |
| 8 | `legal_entities` | `id` (UUID str 36) | Yes | No | `application_id -> applications.id (CASCADE, UNIQUE)` | Index on `tenant_id` |
| 9 | `entity_authorised_persons` | `id` (UUID str 36) | Yes | No | `entity_id -> legal_entities.id (CASCADE)` | Index on `tenant_id` |
| 10 | `beneficial_owners` | `id` (UUID str 36) | Yes | No | `entity_id -> legal_entities.id (CASCADE)` | Index on `tenant_id`, `entity_id` |
| 11 | `entity_ownership_links` | `id` (UUID str 36) | Yes | No | `root_entity_id -> legal_entities.id (CASCADE)` | Index on `tenant_id`, `root_entity_id` |
| 12 | `customer_addresses` | `id` (UUID str 36) | Yes | No | `application_id -> applications.id (CASCADE)` | Index on `tenant_id`, `application_id` |
| 13 | `customer_consents` | `id` (UUID str 36) | Yes | No | `application_id -> applications.id (CASCADE)` | Index on `tenant_id`, `application_id` |
| 14 | `v_cip_sessions` | `id` (UUID str 36) | Yes | No | `application_id -> applications.id (CASCADE)` | Index on `tenant_id`, `application_id` |
| 15 | `screening_cases` | `id` (UUID str 36) | Yes | No | `application_id -> applications.id (CASCADE)` | Index on `tenant_id`, `application_id` |
| 16 | `screening_matches` | `id` (UUID str 36) | Yes | No | `case_id -> screening_cases.id (CASCADE)` | Index on `tenant_id`, `case_id` |
| 17 | `periodic_kyc_reviews` | `id` (UUID str 36) | Yes | No | `application_id -> applications.id (CASCADE)` | Index on `tenant_id`, `application_id` |

---

## 2. Architecture & Schema Findings

1. **Startup Schema Creation vs. Alembic:**
   - `services/api/src/main.py` executes `Base.metadata.create_all` during `lifespan`. In production PostgreSQL, schema evolution should be managed exclusively via `alembic upgrade head` with `create_all` gated to `FEONK_ENV == "development"` / SQLite test mode.
2. **PostgreSQL vs. SQLite Compatibility:**
   - All 17 models use portable SQLAlchemy types (`String`, `Text`, `Integer`, `Float`, `Boolean`, `DateTime(timezone=True)`, `JSON`, `Enum`).
   - `002_kyb_aml_fraud_rbi_tables.py` uses `op.batch_alter_table('applications')`, which is SQLite-safe and PostgreSQL-compatible.
   - **Note:** `alembic upgrade head` has not yet been executed against a live PostgreSQL 16 container in this audit; all 120 passing tests ran against SQLite.
3. **Missing Unique Constraint on Active Final Decisions (`reviews`):**
   - `AGENTS.md` requires a unique constraint preventing simultaneous conflicting active final decisions. `reviews` has `is_active_decision` but no partial unique index (`CREATE UNIQUE INDEX ... ON reviews (application_id) WHERE is_active_decision = true`).
4. **Missing Soft Deletion & Retention Metadata:**
   - No `deleted_at` / `retention_expires_at` / `legal_hold` columns exist on `applications`, `documents`, or `fraud_assessments` to enforce PMLA 5-year post-relationship retention vs. DPDP erasure.
5. **Missing Entities Required for Full Production Multi-Tenant SaaS:**
   - `tenants` (tenant metadata, status, encryption key alias, retention policy)
   - `api_keys` (hashed `X-API-Key` credentials, rotation, expiry, revocation — **P0 blocker**)
   - `users` / `reviewer_assignments` (persistent RBAC user directory & persistent reviewer assignment/locks)
   - `provider_configurations` (per-tenant provider mode, encrypted credentials, rate limits)
   - `webhook_endpoints` & `webhook_deliveries` (currently `webhooks.py` only signs payloads; no persistence or retry queue)
   - `transactions` (full transaction ledger separate from `fraud_assessments` snapshots)
   - `data_retention_policies` (jurisdiction/tenant-level retention & purge schedules)
   - `compliance_cases` (unified STR/EDD case management linking AML + Fraud + KYC)
6. **Concurrent Audit Writes Risk:**
   - `audit_logs` enforces `UniqueConstraint("tenant_id", "sequence_number")`, but `digilocker.py` and `applications.py` compute `next_seq = last_log.sequence_number + 1` without a tenant-level row lock (`SELECT ... FOR UPDATE` or advisory lock), which can raise `IntegrityError` under concurrent requests for the same tenant.
