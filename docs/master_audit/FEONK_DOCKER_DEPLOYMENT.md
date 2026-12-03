# FEONK Docker Deployment

**Files:** `docker-compose.yml`, `.dockerignore`, `services/api/Dockerfile`, `services/workers/Dockerfile`, `Makefile`

## Profiles
- `lite` (Default, 8 GB RAM): `feonk-api`, `feonk-postgres` (`${POSTGRES_PORT:-5433}:5432`), `feonk-redis` (`--maxmemory 96mb`), `feonk-minio` (`adobe/s3mock`).
- `full`: Adds `feonk-kafka`, `feonk-kafka-ui` (`:8085`), `feonk-ocr-worker`, `feonk-verification-worker`, `feonk-audit-worker`.
- `monitoring`: `feonk-prometheus` (`:9090`), `feonk-grafana` (`:3000`), `feonk-loki` (`:3100`, `user: "0:0"`), `feonk-promtail`.
- `mlops`: `feonk-mlflow` (`${MLFLOW_PORT:-5001}:5000`), `feonk-ml-trainer`, `feonk-ml-cron`.
- `security`: `feonk-clamav`.
