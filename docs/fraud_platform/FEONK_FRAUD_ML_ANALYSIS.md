# FEONK Fraud — Phase 0 ML Analysis

## Existing State
- **Model:** Scikit-Learn `Pipeline` (`StandardScaler` + `RandomForestClassifier`), `sklearn 1.7.2` installed.
- **Features (11):** Extracted in `services/api/src/fraud/application/features.py` (`TransactionFeatureExtractor`) and `ml/data/generator.py` (`FEATURE_COLUMNS`).
- **Artifacts & Registry:** `ml/artifacts/v1/` with SHA-256 verification in `FraudModelRegistry` (`model_registry.py`), startup preload in `main.py`, `promote_model()`, `rollback_model()`.
- **Local Environment Check:** `lightgbm`, `xgboost`, and `mlflow` are currently `NOT_INSTALLED` in the local Python venv (`mlflow` exists in Docker `--profile mlops`).

## Target Phase 4–5 Work
1. Add `lightgbm` and `xgboost` (and `mlflow` optional/mlops) to `pyproject.toml`.
2. Build shared point-in-time feature pipeline + chronological train/val/test splitter (no random shuffle leakage).
3. Compare **Logistic Regression**, **Random Forest (baseline)**, **LightGBM**, and **XGBoost** on verified labels using PR-AUC, Precision, Recall, Calibration (Brier score), False-Positive Cost, Fraud Loss Captured, and Inference Latency.
4. Select champion strictly from actual evaluation output (no pre-declared winner).
5. Add shadow inference + bounded concurrency + strict non-zero fail-safe on inference errors.
