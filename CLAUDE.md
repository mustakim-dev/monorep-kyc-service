# FEONK KYC — Backend Engineering Guidelines

Refer to [AGENTS.md](file:///Users/mustakimshaikh/Downloads/Ai-assiatant-KYC/AGENTS.md) for the complete **Backend Master Context (v2)**.

## Quick Reference for Autonomous Agents & Developers

1. **Scope:** Backend services, workers, storage, schemas, APIs, and Frontend Integration Kit. Do not implement reviewer frontend UI.
2. **Docker Profiles:**
   - Default: `docker compose --profile lite up`
   - Complete: `docker compose --profile full up`
3. **Core Mandates:**
   - **Concurrency:** Optimistic locking (`version` column), atomic transactions, idempotent endpoints (`Idempotency-Key`).
   - **Audit & Evidence:** Tamper-evident hash chain for all events, signed checkpoints, full evidence provenance.
   - **PII Protection:** AES-GCM-256 field encryption, separation of KMS keys from app secrets, zero PII in logs/traces.
   - **Reliability:** Transactional outbox for all async jobs; lite mode must mark jobs `pending_dispatch` without silent drops.
   - **Provider Integrations:** Pluggable providers with circuit breakers, timeout budgets, and reconciliation workers.
   - **Governance:** OpenAPI 3.1 contract source of truth; breaking changes guarded in CI; auto-generated client types.
