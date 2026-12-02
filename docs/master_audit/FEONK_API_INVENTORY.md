# FEONK API Inventory

Live OpenAPI specification is served at `/openapi.json`, Swagger UI at `/docs`, ReDoc at `/redoc`, and exported to `packages/frontend-integration-kit/openapi.json`.

## Core Route Groups
- **Health & Observability:** `GET /health`, `GET /ready`, `GET /api/v1/health`, `GET /api/v1/ready`, `GET /metrics`, `GET /db-docs`, `GET /console`
- **Applications & Lifecycle:** `POST/GET/PATCH /api/v1/applications/{id}`, `POST .../submit`, `GET .../tracking`, `POST .../finalize`, `GET .../outcome`, `GET .../pii`, `GET .../audit-trail`, `POST .../decisions`, `POST/DELETE .../lock`, `GET /api/v1/applications/queue/health`
- **Documents & OCR:** `POST/GET /api/v1/applications/{id}/documents/upload`, `presigned-upload`, `{doc_id}/confirm`, `{doc_id}/download`, `POST /api/v1/ocr/scan`
- **Verifications & DigiLocker:** `POST/GET /api/v1/applications/{id}/verifications`, `GET /api/v1/digilocker/authorize`, `GET /api/v1/digilocker/callback`, `POST /api/v1/digilocker/request-otp`, `POST /api/v1/digilocker/verify-otp`
- **Individual & Retailer KYC:** `POST /api/v1/kyc/{id}/individual/address`, `consents`, `consents/{cid}/withdraw`, `verify/ckyc`, `verify/vcip/start`, `verify/vcip/complete`, `verify/bank-account`, `webhooks/bank-verification`, `verify/gstin`, `verify/shop-cpv`, `verify/face-liveness`
- **Business KYB & UBO:** `POST /api/v1/kyc/{id}/business/profile`, `authorised-persons`, `beneficial-owners`, `ownership-graph`, `validate-document-purpose`
- **AML & Periodic Review:** `POST/GET /api/v1/kyc/{id}/screening`, `matches/{mid}/resolve`, `screening/export-str`, `periodic-review`, `periodic-review/{rid}/send-notice`
- **Fraud ML, Rules & Alerts (`/fraud/*` & `/api/v1/fraud/*`):** `score`, `model/info`, `model/promote`, `model/rollback`, `assessments/{tid}`, `assessments/{aid}/feedback`, `metrics/drift`, `rules`, `alerts` (`assign`, `transition`, `acknowledge`, `resolve`), `webhooks`, `webhooks/deliveries`
- **Policies:** `GET /api/v1/policies`, `GET /api/v1/policies/{jurisdiction_code}`
