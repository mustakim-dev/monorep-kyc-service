# FeonkPay — KYC/KYB & Fraud Detection Backend

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688.svg)](https://fastapi.tiangolo.com/)
[![Docker](https://img.shields.io/badge/Docker-Lite%20%7C%20Full-2496ED.svg)](https://www.docker.com/)
[![Tests](https://img.shields.io/badge/tests-175%20passing-brightgreen.svg)](#testing--quality)

FeonkPay's identity and risk backend handles **Retailer Registration KYC**, **Business KYB**, **AML/PEP Screening**, and **Real-Time Transaction Fraud Scoring** (`POST /fraud/score`). It is built with FastAPI, SQLAlchemy, PostgreSQL (with SQLite fallback for local dev), Redis, S3/MinIO, Scikit-Learn, and optional Kafka workers.

There is no separate reviewer frontend repo here—your **NestJS** app and external clients integrate via REST, OpenAPI 3.1, and the TypeScript SDK in [`packages/frontend-integration-kit/`](packages/frontend-integration-kit/). For local testing, there is a built-in **4-Tab Developer Console** at `/console` and interactive **DB Schema Docs** at `/db-docs`.

---

## System Architecture

![FeonkPay End-to-End Platform Overview](docs/images/feonkpay_platform_overview.jpg)

![FeonkPay Service Architecture](docs/images/feonkpay_architecture.jpg)

---

## Retailer Registration & KYC Flow (Miro Workflow)

![FeonkPay Retailer Registration & KYC Outcome Flow](docs/images/kyc_retailer_flow.jpg)

```mermaid
flowchart LR
    NestJS["NestJS Retailer Registration"] --> Create["POST /applications + Upload Docs"]
    Create --> Check["OCR (Tesseract) + Forensics + Risk Score"]
    Check -->|"Review required"| Review["Manual Review (Maker-Checker / 4-Eyes)"]
    Check -->|"Clean check result"| Outcome{"KYC Outcome\nGET /applications/{id}/outcome"}
    Review -->|"Reviewer decision"| Outcome
    Outcome -->|"APPROVED"| Done["NestJS Records Approval\nRegistration Complete"]
    Outcome -->|"REJECTED"| Reject["Record Rejection\nShow Support / Appeal Path"]
    Outcome -->|"NEEDS_CORRECTION"| Fix["Show Missing / Invalid Fields\nPATCH /applications/{id} + Resubmit"]
    Fix -->|"POST /submit"| Check
```

### Real-Time Fraud Intelligence & Auto-Train Flow

```mermaid
flowchart LR
    Txn["POST /fraud/score\n(Idempotency-Key + 10s Policy Cache)"] --> Vel["Redis Lua Velocity\n(5m / 1h / 24h + PG Rehydration)"]
    Vel --> ML["Calibrated HistGradientBoosting (v1)\n+ Non-Blocking Shadow Model"]
    ML --> Rules["Versioned Rules + Policy Thresholds\n(APPROVE / REVIEW / DECLINE)"]
    Rules -->|"REVIEW / DECLINE"| Case["Auto-Opened FraudCase\n+ Compliance Alert + Outbox"]
    Case -->|"Analyst Resolve / Feedback"| FB["FraudFeedback Store"]
    FB -->|"auto_train.py + IEEE-CIS Adapter"| Gate{"Promotion Gate\n(PR-AUC & Brier)"}
    Gate -->|"Pass"| Promote["Promote Active Model"]
    Gate -->|"Hold"| Shadow["Stage as Shadow Model"]
```

---

## Live Local URLs

Once the server is running (`127.0.0.1:8000`), you can open any of these directly in your browser:

| Interface | URL | Purpose |
|---|---|---|
| **4-Tab Developer Console** | [http://127.0.0.1:8000/console](http://127.0.0.1:8000/console) (also `/`) | Test `1. AI-Assisted & Hybrid KYC`, `2. ML Fraud Scoring, Auto-Train & Feedback`, `3. Versioned Rules & Policies`, and `4. Alerts, Cases & Verified Feedback` |
| **Swagger UI** | [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) | Interactive API explorer ("Try it out") |
| **ReDoc API Docs** | [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc) | Three-panel API reference |
| **PostgreSQL Schema Docs** | [http://127.0.0.1:8000/db-docs](http://127.0.0.1:8000/db-docs) | ReDoc-style 24-table schema & copyable PostgreSQL DDL |
| **OpenAPI 3.1 Spec** | [http://127.0.0.1:8000/openapi.json](http://127.0.0.1:8000/openapi.json) | Raw spec for Postman / NestJS / SDK generation |
| **Health & Readiness** | [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health) · [http://127.0.0.1:8000/ready](http://127.0.0.1:8000/ready) | Liveness & DB/Redis/Storage readiness probes |
| **Prometheus Metrics** | [http://127.0.0.1:8000/metrics](http://127.0.0.1:8000/metrics) | HTTP latency, queue depth, and app counters |

---

## Quick Start

### 1. Run Locally (Fastest — `< 150 MB` RAM, Recommended for 8 GB Laptops)

```bash
python3 -m pip install -e ".[dev,workers]"
python3 -m uvicorn services.api.src.main:app --host 127.0.0.1 --port 8000 --reload
```

### 2. Run with Docker (Memory-Capped Profiles)

* **Lite profile (Best Docker option for 8 GB laptops — API, Postgres, Redis, S3Mock with strict `mem_limit` caps):**
  ```bash
  make up-lite
  ```
* **Monitoring profile (Grafana, Prometheus, Loki — start only when inspecting dashboards):**
  ```bash
  make up-monitoring
  ```
* **MLOps profile (MLflow on `:5001`, ML Trainer, weekly Cron):**
  ```bash
  docker-compose --profile mlops up -d feonk-mlflow
  ```
* **Full profile (16 GB+ machines / staging — adds Kafka, workers, Nginx):**
  ```bash
  make up-full
  ```
* **Production Server & Migrations (PostgreSQL 16 + Multi-Worker):**
  ```bash
  export FEONK_ENV=production
  alembic upgrade head
  uvicorn services.api.src.main:app --host 0.0.0.0 --port 8000 --workers 4
  ```
* **ClamAV (`security` profile — ~1.5 GB RAM, optional):** `docker-compose --profile security up -d feonk-clamav`

> **8 GB Mac / Low-Disk Tip:** `.dockerignore` keeps image builds small, and `docker-compose.yml` caps container RAM/JVM heaps. If you only need API + Console + `/db-docs`, use `make dev` or `make up-lite` and stop unused containers with `make down`. To reclaim Docker disk space, run `docker system prune -af`.

| Service | Local URL | Default Username | Default Password | Notes |
|---|---|---|---|---|
| **Grafana** | `http://localhost:3000` | `admin` | `admin` | Set via `GRAFANA_USER` / `GRAFANA_PASSWORD` (`make up-monitoring`) |
| **Prometheus** | `http://localhost:9090` | None *(local)* | None *(local)* | Scrapes `/metrics`; put behind reverse-proxy basic auth in prod |
| **Loki** | `http://localhost:3100` | None *(local)* | None *(local)* | Internal log store queried by Grafana (`make up-monitoring`) |
| **Kafka UI** | `http://localhost:8085` | `admin` | `feonk_kafka_dev` | Login form enabled via `KAFKA_UI_USER` / `KAFKA_UI_PASSWORD` (`make up-full`) |
| **MLflow Tracking** | `http://localhost:5001` | None *(local)* | None *(local)* | Mapped to `5001` to avoid macOS AirPlay on `5000` (`--profile mlops`) |
| **PostgreSQL 16** | `localhost:5433` | `feonk_user` | `feonk_secret_pass` | Mapped to `5433` to avoid local Postgres `5432` conflict (`make up-lite`) |
| **S3Mock / MinIO** | `http://localhost:9000` | `feonk_minio` | `feonk_minio_pass` | Local S3 bucket `feonk-documents` (`make up-lite`) |

> **Security Note:** All usernames and passwords above are **local development defaults only**. Override them via environment variables / AWS Secrets Manager before any staging or production deployment.

---

## Core API Endpoints

All protected endpoints use `X-Tenant-ID` plus either `Authorization: Bearer <JWT>` or a DB-verified `X-API-Key` (`feonk_<mode>_<tenant_id>_<secret>`). Development fallback without a token only runs when `FEONK_ENV=development`.

| Area | Key Endpoints |
|---|---|
| **Retailer KYC & NestJS Integration** | `POST /api/v1/applications` (saves unfinished data in `DRAFT`/pending with AES-256-GCM PII), `GET /api/v1/applications/{id}`, `PATCH /api/v1/applications/{id}`, `POST /api/v1/applications/{id}/submit`, `GET /api/v1/applications/{id}/tracking` (`failed_step`, `failed_document_id`, `failure_reason`, `redirect_step`), `POST /api/v1/applications/{id}/finalize` (`APPROVED` / `REJECTED` / `REQUIRES_INFO`), `GET /api/v1/applications/{id}/audit-trail` (HMAC-SHA256), `GET /api/v1/applications/{id}/report.pdf` (Case Compliance PDF), `GET /api/v1/applications/{id}/outcome`, `GET /api/v1/applications/{id}/pii` |
| **Documents, OCR & Forensics** | `POST /api/v1/applications/{id}/documents/upload`, `POST .../presign-upload`, `POST .../confirm`, `GET .../download-url`, `POST /api/v1/ocr/scan` |
| **Verifications & DigiLocker** | `POST /api/v1/applications/{id}/verifications`, `GET /api/v1/digilocker/authorize`, `GET /api/v1/digilocker/callback`, `POST /api/v1/digilocker/request-otp`, `POST /api/v1/digilocker/verify-otp` |
| **Reviews & Governance** | `POST /api/v1/applications/{id}/decisions` (`APPROVE`, `REJECT`, `REQUEST_MORE_INFO`, `ESCALATE`, `SEND_TO_SENIOR`), `POST /api/v1/applications/{id}/lock`, `DELETE .../lock`, `GET /api/v1/applications/queue/health` |
| **Business KYB & Individual RBI** | `POST /api/v1/kyb/{id}/entity`, `POST .../authorised-persons`, `POST .../beneficial-owners`, `POST .../ownership-links`, `GET .../bo-graph`, `POST /api/v1/kyc/{id}/business/verify-cin` (MCA CIN/LLPIN), `POST /api/v1/kyc/{id}/business/verify-udyam` (MSME Udyam), `POST /api/v1/kyc/{id}/individual/address`, `POST .../consents`, `POST .../verify/ckyc`, `POST .../verify/vcip/start`, `POST .../verify/face-liveness`, `POST .../verify/bank-account` (Penny-Drop & IFSC), `POST .../webhooks/bank-verification`, `POST .../verify/gstin`, `POST .../verify/shop-cpv` (Geo-Tagged Shop CPV) |
| **AML & Periodic Reviews** | `POST /api/v1/kyc/{id}/screening`, `POST .../matches/{mid}/resolve`, `GET .../screening/export-str`, `POST /api/v1/kyc/{id}/periodic-review` |
| **ML Fraud, Rules & Alerts** | `POST /fraud/score` (DB `request_sha256` `409` idempotency, policy-driven `decision_outcome` `APPROVE`/`REVIEW`/`DECLINE`, non-blocking shadow scoring, `TransactionEvent`, `TransactionFeature`, `FraudDecisionReason`), `GET /api/v1/fraud/model/info`, `GET /api/v1/fraud/models`, `POST .../model/promote`, `POST .../model/rollback`, `POST .../model/shadow`, `POST/GET .../model/auto-train(/status)`, `GET /api/v1/fraud/assessments/{txn_id}`, `GET .../assessments/{id}/reasons`, `GET /api/v1/fraud/transactions/{txn_id}/assessments`, `POST .../feedback`, `GET /api/v1/fraud/feedback`, `GET /api/v1/fraud/metrics/drift`, `GET/POST/PATCH /api/v1/fraud/rules`, `GET .../rules/{id}/versions`, `GET/POST /api/v1/fraud/policies`, `GET/PATCH /api/v1/fraud/cases`, `POST .../cases/{id}/resolve`, `GET /api/v1/fraud/alerts`, `POST .../assign`, `POST .../transition`, `POST .../acknowledge`, `POST .../resolve`, `POST/GET /api/v1/fraud/webhooks`, `GET /api/v1/fraud/health/live`, `GET /api/v1/fraud/health/ready` |
| **Global Jurisdiction Policies** | `GET /api/v1/policies`, `GET /api/v1/policies/{jurisdiction_code}` (`IN`, `US`, `GB`, `EU`, `SG`, `AE`) |

---

## PostgreSQL Database Schema Design (24 Tables)

Full ER diagram and retention rules live in [POSTGRES_DB_DESIGN.md](docs/POSTGRES_DB_DESIGN.md), ORM models in [entities.py](services/api/src/models/entities.py), Alembic migrations in `alembic/versions/001`–`007`, and interactive DDL at **`http://127.0.0.1:8000/db-docs`**.

| Domain | Table Name | Key Fields |
|---|---|---|
| **Core KYC & Evidence** | `applications` | `id`, `tenant_id`, `customer_type`, `status`, `version`, `submitter_id`, `encrypted_full_name`, `encrypted_dob`, `encrypted_tax_id`, `encrypted_phone_number`, `encrypted_email`, `risk_score`, `risk_tier`, `is_pep_or_sanctioned`, `first_approver_id`, `is_auto_approval_sample` |
| **Core KYC & Evidence** | `documents` | `id`, `tenant_id`, `application_id`, `document_type`, `file_sha256`, `storage_path`, `file_size_bytes`, `mime_type`, `ocr_status`, `ocr_model_version`, `ocr_extracted_data`, `ocr_confidence_score` |
| **Core KYC & Evidence** | `verifications` | `id`, `tenant_id`, `application_id`, `provider_id`, `execution_mode`, `provider_transaction_ref`, `status`, `response_payload` |
| **Core KYC & Evidence** | `reviews` | `id`, `tenant_id`, `application_id`, `reviewer_id`, `decision`, `reason`, `reviewer_ip`, `version_at_decision`, `system_risk_tier`, `reviewer_risk_tier`, `is_override`, `is_active_decision` |
| **Business KYB & BO** | `legal_entities` | `id`, `tenant_id`, `application_id`, `legal_name`, `trade_name`, `constitution_type`, `encrypted_entity_pan`, `encrypted_cin`, `encrypted_llpin`, `encrypted_gstin`, `encrypted_udyam_number`, `nature_of_business`, `entity_status` |
| **Business KYB & BO** | `entity_authorised_persons` | `id`, `tenant_id`, `entity_id`, `full_name`, `role`, `encrypted_pan`, `authority_document_ref`, `verification_status` |
| **Business KYB & BO** | `beneficial_owners` | `id`, `tenant_id`, `entity_id`, `full_name`, `ownership_percentage`, `voting_right_percentage`, `control_type`, `is_direct_owner`, `is_indirect_owner`, `is_senior_managing_official`, `ownership_chain` |
| **Business KYB & BO** | `entity_ownership_links` | `id`, `tenant_id`, `root_entity_id`, `owner_id`, `owner_name`, `owner_is_natural_person`, `target_id`, `ownership_percentage` |
| **Individual, DPDP & V-CIP** | `customer_addresses` | `id`, `tenant_id`, `application_id`, `address_type`, `address_line_1`, `city`, `state_code`, `postal_code`, `country_code`, `proof_document_id`, `verification_status` |
| **Individual, DPDP & V-CIP** | `customer_consents` | `id`, `tenant_id`, `application_id`, `purpose`, `notice_version`, `consent_status`, `captured_at`, `withdrawn_at` |
| **Individual, DPDP & V-CIP** | `v_cip_sessions` | `id`, `tenant_id`, `application_id`, `officer_id`, `liveness_passed`, `geo_lat`, `geo_lon`, `in_india`, `recording_reference`, `status` |
| **AML & Periodic Reviews** | `screening_cases` | `id`, `tenant_id`, `application_id`, `screening_status`, `list_version`, `provider_name`, `screened_at` |
| **AML & Periodic Reviews** | `screening_matches` | `id`, `tenant_id`, `case_id`, `list_source`, `matched_name`, `match_score`, `disposition`, `disposition_reason`, `resolved_by` |
| **AML & Periodic Reviews** | `periodic_kyc_reviews` | `id`, `tenant_id`, `application_id`, `risk_category`, `interval_years`, `last_kyc_updated_at`, `next_kyc_due_at`, `review_status`, `advance_notice_count`, `reminder_count` |
| **AI Transaction Fraud** | `fraud_assessments` | `id`, `tenant_id`, `transaction_id`, `fraud_score`, `risk_level`, `model_version`, `status`, `risk_factors`, `features_snapshot`, `latency_ms`, `analyst_label`, `analyst_feedback_notes`, `feedback_by` |
| **AI Transaction Fraud** | `fraud_rules` | `id`, `tenant_id`, `rule_code`, `name`, `rule_type`, `threshold_config`, `risk_points`, `is_active` |
| **AI Transaction Fraud** | `compliance_alerts` | `id`, `tenant_id`, `assessment_id`, `transaction_id`, `severity`, `fraud_score`, `triggered_rules`, `notification_status`, `notification_channels`, `status`, `assigned_to`, `acknowledged_by`, `resolved_by`, `resolution_notes` |
| **Security & Governance** | `api_keys` | `id`, `tenant_id`, `key_prefix`, `key_hash`, `role`, `is_active`, `expires_at`, `revoked_at` |
| **Security & Governance** | `tenants` | `id`, `name`, `jurisdiction_code`, `policy_version`, `is_active` |
| **Webhooks & Retention** | `webhook_endpoints` | `id`, `tenant_id`, `url`, `event_types`, `encrypted_signing_secret`, `is_active` |
| **Webhooks & Retention** | `webhook_deliveries` | `id`, `tenant_id`, `endpoint_id`, `event_type`, `payload`, `status`, `http_status`, `attempt_count`, `last_error` |
| **Webhooks & Retention** | `data_retention_policies` | `id`, `tenant_id`, `jurisdiction_code`, `record_category`, `retention_days`, `legal_hold_enabled` |
| **Immutable Logs & Outbox** | `audit_logs` | `id`, `tenant_id`, `sequence_number`, `event_type`, `event_data`, `actor_id`, `actor_role`, `prev_hash`, `event_hash`, `checkpoint_signature`, `timestamp` |
| **Immutable Logs & Outbox** | `outbox_messages` | `id`, `tenant_id`, `topic`, `payload`, `status`, `retry_count`, `error_message`, `dispatched_at` |

---

## ML Training, Auto-Train & Benchmarks

```bash
# Train & compare models (entity-disjoint temporal split + validation-only sigmoid calibration)
python3 -m ml.training.train

# Train using external IEEE-CIS dataset (download CSVs to ml/data/raw/ — gitignored)
python3 -m ml.training.train --dataset-path ml/data/raw/train_transaction.csv --identity-path ml/data/raw/train_identity.csv --dataset-format ieee_cis

# Run automated retraining pipeline (DB feedback + bootstrap + promotion gate / shadow staging)
python3 -m ml.training.auto_train --n-samples 10000

# Benchmark end-to-end API concurrency latency (p50 / p95 / p99 & throughput)
python3 -m ml.evaluation.benchmark_api --requests 50 --concurrency 10
```

## Testing & Quality

```bash
# Run full test suite (175 tests)
python3 -m pytest tests -q

# Run static checks (same as GitHub Actions CI)
python3 -m flake8 services/ ml/ tests/ --select=E9,F63,F7,F82 --show-source --statistics
python3 -m mypy services/api/src/fraud/application/rule_engine.py services/api/src/kyb/jurisdiction_policies.py services/api/src/core/storage.py services/api/src/core/security.py
```

### What's Ready vs. What's Needed Before Live Production

* **Ready in Code:** Multi-tenant isolation, DB-verified `api_keys`, AES-GCM-256 PII encryption with key rotation, HMAC-SHA256 audit chain, Maker-Checker & Four-Eyes approvals, `PATCH` correction + `GET /outcome` for NestJS, Tesseract OCR + forensics, calibrated `HistGradientBoosting` v1 (`/fraud/score`), versioned Velocity/Geo/Device rules & threshold policies, non-blocking shadow inference, automated retraining pipeline + IEEE-CIS adapter, compliance auto-flagging, S3/MinIO backend, and AWS Terraform (`infra/aws/`).
* **Needed Before Live Launch:** Commercial/government onboarding & live credentials (Cashfree/Surepass/ITD DSC, DigiLocker API Setu, UIDAI AUA/OVSE, CERSAI FI Code, live AML feed), live WebRTC V-CIP liveness/face-matching, retraining the fraud model on real transaction data (currently synthetic PaySim), running `alembic upgrade head` on PostgreSQL 16 + AWS Terraform apply, and external VAPT/compliance sign-off.

---

## Documentation Index

* [PostgreSQL Database Design](docs/POSTGRES_DB_DESIGN.md)
* [Final Production Readiness Report](docs/FINAL_PRODUCTION_READINESS_REPORT.md)
* [Security Audit](docs/audit/02_SECURITY_AUDIT.md) · [Provider Matrix](docs/audit/04_PROVIDER_INTEGRATION_MATRIX.md) · [Test Results](docs/audit/05_TEST_RESULTS.md)
* [India Regulatory Gap Analysis](docs/compliance/INDIA_REGULATORY_GAP_ANALYSIS.md) · [Global Compliance Matrix](docs/compliance/GLOBAL_COMPLIANCE_MATRIX.md) · [AI Governance](docs/compliance/AI_GOVERNANCE.md)
* [AWS Production Readiness](docs/deployment/AWS_PRODUCTION_READINESS.md) · [Implementation Roadmap](docs/IMPLEMENTATION_ROADMAP.md)
* [Frontend / NestJS Integration Kit](packages/frontend-integration-kit/README.md)
