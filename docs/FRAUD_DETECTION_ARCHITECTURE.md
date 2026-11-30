# FEONK AI Transaction Fraud Detection — Architecture Overview

## 1. System Design & Integration Approach
The AI-Powered Transaction Fraud Detection module integrates into the existing FEONK KYC/KYB FastAPI platform as a **clean modular monolith domain** (`services/api/src/fraud/`). It reuses the existing async SQLAlchemy engine, tenant isolation middleware, JWT/RBAC dependencies, correlation ID logging, and global exception handling.

```mermaid
flowchart TD
    Client["Payment Gateway / Client (POST /fraud/score)"]
    
    subgraph Ingress ["FastAPI Ingress Layer"]
        Router["Fraud Router (/fraud/score & /api/v1/fraud/score)"]
        Auth["RBAC & Tenant Isolation (X-Tenant-ID, JWT)"]
        DTO["Pydantic v2 Schema Validation"]
    end

    subgraph DomainApplication ["Fraud Application & Domain Layer"]
        Service["FraudPredictionService"]
        Features["TransactionFeatureExtractor (11 Ordered Features)"]
        Explainer["Risk Factor Explainer"]
    end

    subgraph Infrastructure ["ML Infrastructure & Persistence"]
        Registry["FraudModelRegistry (SHA-256 Checksum Verified)"]
        Artifact[("ml/artifacts/v1/model.joblib")]
        Repo["FraudAssessmentRepository"]
        DB[("PostgreSQL / SQLite: fraud_assessments")]
    end

    Client --> Router --> Auth --> DTO --> Service
    Service --> Features --> Registry
    Registry --> Artifact
    Service --> Explainer
    Service --> Repo --> DB
    Service -- "Returns {transaction_id, fraud_score, risk_level, model_version}" --> Client
```

## 2. Key Architectural Decisions
- **Zero-Latency Preloading:** The ML model artifact (`v1`) is preloaded into memory during FastAPI `lifespan` startup, preventing disk I/O during real-time scoring.
- **Non-Blocking Async Inference (`asyncio.to_thread`):** CPU-bound `predict_proba` execution is offloaded via `await asyncio.to_thread(...)` so concurrent API bursts never block the FastAPI `asyncio` event loop, while `n_jobs=1` avoids joblib thread-pool spawning overhead (`~2.11 ms` per transaction).
- **Model Integrity & Governance:** `FraudModelRegistry` verifies the SHA-256 checksum of `model.joblib` against `metadata.json` and checks `approved_for_serving: true` before serving predictions.
- **No Auto-Blocking by Default:** In compliance with Section 10 guidelines, `/fraud/score` outputs an estimated probability (`[0.0, 1.0]`) and risk classification (`LOW`, `MEDIUM`, `HIGH`), never proof of fraud, allowing downstream systems to apply approved business rules.
- **Tenant-Scoped Audit Persistence:** Every scoring decision is persisted in the `fraud_assessments` table partitioned by `tenant_id` and indexed on `(tenant_id, transaction_id)`.
