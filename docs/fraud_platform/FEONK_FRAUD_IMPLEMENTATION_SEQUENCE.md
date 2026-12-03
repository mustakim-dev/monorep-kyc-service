# FEONK Fraud — Implementation Sequence & Risks

## Milestone Plan (Phase-by-Phase)
1. **Milestone 1 (Phase 1 & 2 — DB + Transaction Reliability):** Alembic migration `007` (new fraud tables, `Numeric(18,4)`, indexes, PG RLS) + `fraud_idempotency_records` with request-hash conflict checks + outbox/DLQ reconciliation.
2. **Milestone 2 (Phase 3 — Redis Lua Feature Engine):** Atomic Lua scripts for `5m`, `1h`, `24h` counts, rolling amounts, failed attempts, device/IP activity + PostgreSQL fallback & counter rehydration.
3. **Milestone 3 (Phase 4 & 5 — Multi-Model ML & Shadow Inference):** Chronological split, train/compare Logistic Regression, Random Forest, LightGBM, XGBoost, calibration, MLflow logging, shadow inference.
4. **Milestone 4 (Phase 6, 7 & 8 — Rules, Decision Engine, APIs & Cases):** Versioned rules, `APPROVE/REVIEW/DECLINE/PENDING/ERROR` policy precedence, missing `/api/v1/fraud/*` endpoints, case investigation & verified feedback.
5. **Milestone 5 (Phase 9 & 10 — Admin UI + Playwright + Load Testing):** 11-view Fraud Admin UI, Playwright E2E tests, Locust/async load tests.
6. **Milestone 6 (Phase 11, 12 & 13 — Docker, MLOps, Compliance & Final Docs):** Non-root Docker hardening, drift/shadow/canary, 12 required final `FEONK_FRAUD_*.md` docs.

## Risks & Rollback Strategy
- **Risk:** Adding tables/columns could break existing `/fraud/score` or KYC tests. **Mitigation:** Expand-and-contract migrations (`007` reversible `downgrade()`), keep `/fraud/score` backward-compatible, run `pytest` after every milestone.
- **Risk:** `lightgbm`/`xgboost` binary install on macOS/Docker. **Mitigation:** Test `pip install` in Milestone 3 and keep `RandomForest` baseline intact.
