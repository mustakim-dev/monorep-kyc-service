# FEONK Transaction Fraud Detection — REST API Documentation

## 1. Authentication & Headers
All endpoints enforce multi-tenant isolation and RBAC via:
- `X-Tenant-ID`: Tenant identifier (e.g. `tenant_fintech_alpha`)
- `Authorization`: `Bearer <JWT_TOKEN>` (requires `applications:read` permission)

## 2. Primary Endpoint: `POST /fraud/score` (also `/api/v1/fraud/score`)

### Request Body
```json
{
  "transaction_id": "TXN1001",
  "amount": 15000,
  "transaction_hour": 2,
  "transaction_frequency": 8,
  "is_new_device": true,
  "is_new_location": true
}
```

### Optional Enrichment Fields
- `avg_transaction_amount` (float > 0)
- `account_age_days` (int >= 0, default 30)
- `failed_attempts` (int >= 0, default 0)
- `transaction_type` (string, default `"TRANSFER"`)

### Response (`200 OK`)
```json
{
  "transaction_id": "TXN1001",
  "fraud_score": 0.91,
  "risk_level": "HIGH",
  "model_version": "v1",
  "assessment_id": "e4d12b7c-...",
  "risk_factors": [
    "Unrecognized new device combined with new location",
    "High transaction velocity (8 txns in window)",
    "Unusual off-hours transaction at hour 2:00",
    "Amount is 10.0x above baseline average"
  ]
}
```

### Configurable Risk Thresholds
- **LOW:** `0.00 – 0.29` (`FRAUD_THRESHOLD_MEDIUM = 0.30`)
- **MEDIUM:** `0.30 – 0.69`
- **HIGH:** `0.70 – 1.00` (`FRAUD_THRESHOLD_HIGH = 0.70`)

## 3. Assessment History: `GET /fraud/assessments/{transaction_id}`
Retrieves persisted fraud assessments for a transaction scoped strictly to the caller's `tenant_id`.

## 4. Error Responses
- `400 Bad Request`: Missing `X-Tenant-ID` header.
- `401 Unauthorized`: Invalid or expired JWT token.
- `422 Unprocessable Content`: Invalid payload (negative/zero amount, `NaN`/`Inf`, hour outside `0-23`, blank `transaction_id`).
- `503 Service Unavailable`: ML model artifact missing or checksum verification failed (no raw filesystem paths exposed).

## 5. Interactive Swagger & ReDoc
- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`
