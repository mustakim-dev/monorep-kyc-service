# FEONK MLOps Documentation

**Modules:** `ml/training/train.py`, `ml/training/retrain_and_promote.py`, `ml/evaluation/evaluate.py`, `scripts/run_retraining.sh`, `services/api/src/fraud/infrastructure/model_registry.py`

## Capabilities
- **MLflow Tracking & Registry:** Configured via `MLFLOW_TRACKING_URI` and `feonk-mlflow` Compose service (`--profile mlops`).
- **Automated Retraining:** `ml/training/retrain_and_promote.py` trains candidate models, compares against production baseline thresholds, and registers approved versions without overwriting production on failure.
- **Weekly Cron:** `scripts/run_retraining.sh` scheduled via `feonk-ml-cron` (`0 2 * * 0`).
- **API Lifecycle:** `GET /api/v1/fraud/model/info`, `POST .../model/promote`, `POST .../model/rollback`, `GET .../metrics/drift`.
