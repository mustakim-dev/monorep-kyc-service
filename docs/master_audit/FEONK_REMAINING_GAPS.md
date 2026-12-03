# FEONK Remaining Gaps & External Dependencies

## External Dependencies (`BLOCKED_EXTERNAL_DEPENDENCY`)
1. **MeitY / API Setu DigiLocker:** `DIGILOCKER_CLIENT_ID`, `DIGILOCKER_CLIENT_SECRET`, HTTPS callback allowlist, `DIGILOCKER_PROVIDER_MODE=production`.
2. **Cashfree (PAN & Bank Penny-Drop):** `CASHFREE_APP_ID`, `CASHFREE_SECRET_KEY`, `CASHFREE_ENV=production`.
3. **Income Tax CPC 2.0 SOAP:** `INCOME_TAX_CLIENT_ID`, `INCOME_TAX_CLIENT_SECRET`, Class 3 DSC (`INCOME_TAX_DSC_CERT_PATH`), `INCOME_TAX_MODE=production`.
4. **AML & Face-Match Live Keys:** `AML_PROVIDER_API_KEY`, `FACE_MATCH_API_URL`, `FACE_MATCH_API_KEY`.

## Cloud Deployment & Operational Hardening Remaining
1. Replace dev `.env` secrets and Grafana/Kafka UI default passwords with Cloud KMS / Secrets Manager.
2. Enable `feonk-clamav` (`--profile security`) and `full` Kafka worker profile in production.
3. Deploy behind TLS API gateway/load balancer with `>= 2` API replicas, managed PostgreSQL (PITR), managed Redis, Kafka, and S3.
4. Execute production smoke tests, penetration testing, and sustained load testing post-deployment.
