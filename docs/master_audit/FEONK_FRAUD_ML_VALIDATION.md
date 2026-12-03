# FEONK Fraud ML Validation

**Modules:** `ml/data/generator.py`, `ml/training/train.py`, `ml/evaluation/evaluate.py`, `services/api/src/fraud/`, `services/api/src/api/v1/fraud.py`

## Model & Features
- **Algorithm:** Scikit-Learn `Pipeline` (`StandardScaler` + `RandomForestClassifier`) over 11 features (`amount`, `transaction_hour`, `transaction_frequency`, `is_new_device`, `is_new_location`, `amount_to_avg_ratio`, `account_age_days`, `failed_attempts`, `is_night_transaction`, `high_velocity_flag`, `device_location_risk`).
- **Observed Evaluation (2026-12-02, 3,000 PaySim-like samples, 2% fraud rate, threshold 0.5):**
  - Precision: `1.0` | Recall: `1.0` | F1: `1.0` | ROC-AUC: `1.0` | PR-AUC: `1.0`
  - Confusion Matrix: `TN=2940, FP=0, FN=0, TP=60`
  - Avg Inference Latency: `0.00186 ms`
- **API & Governance:** `POST /fraud/score` + `/api/v1/fraud/score`, configurable rules (`fraud_rules`), alerts (`compliance_alerts`), feedback, drift, and model promote/rollback.
