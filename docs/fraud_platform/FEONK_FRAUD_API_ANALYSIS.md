# FEONK Fraud — Phase 0 API Analysis

## Existing Endpoints (`services/api/src/api/v1/fraud.py`)
Mounted at both `/fraud/*` and `/api/v1/fraud/*`:
- `POST /score`
- `GET /assessments/{transaction_id}`
- `POST /assessments/{assessment_id}/feedback`
- `GET /model/info`, `POST /model/promote`, `POST /model/rollback`
- `GET /metrics/drift`
- `GET/POST/PATCH /rules`
- `GET /alerts`, `POST /alerts/{alert_id}/{acknowledge|resolve|assign|transition}`
- `POST/GET /webhooks`, `GET /webhooks/deliveries`

## Missing / Target Endpoints (Phase 7)
- `GET /api/v1/fraud/assessments/{id}` (lookup by `assessment_id` in addition to `transaction_id`)
- `GET /api/v1/fraud/transactions/{id}/assessments`
- `GET /api/v1/fraud/cases`, `GET /api/v1/fraud/cases/{id}`, `PATCH /api/v1/fraud/cases/{id}`, `POST /api/v1/fraud/cases/{id}/resolve`
- `POST /api/v1/fraud/feedback` (top-level verified label endpoint)
- `POST /api/v1/fraud/rules/{id}/simulate`
- `GET /api/v1/fraud/models` (list deployments, champion/shadow/candidate)
- `GET /api/v1/fraud/health/live`, `GET /api/v1/fraud/health/ready`
