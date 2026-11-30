# FEONK Fraud Detection — ML Model & Dataset Documentation

## 1. Dataset & Leakage Prevention
- **Benchmark Design:** Modeled on the **PaySim** synthetic mobile-money transaction benchmark (`ml/data/generator.py`), simulating imbalanced fraud patterns (2.0% fraud rate across 20,000 chronologically ordered transactions).
- **Leakage Prevention:**
  - Strict chronological split: **70% Training** (14,000 rows), **15% Validation** (3,000 rows), **15% Held-Out Test** (3,000 rows).
  - `StandardScaler` is fitted exclusively on training folds inside scikit-learn `Pipeline` objects.
  - Only point-in-time observable features are used.
- **Limitation Notice:** Synthetic benchmark performance validates pipeline correctness, feature stability, and code reproducibility; it does **not** prove real-world production fraud accuracy without retraining on actual labeled historical transactions.

## 2. Feature Schema (`v1` — 11 Features)
| # | Feature Name | Type | Description |
|---|---|---|---|
| 1 | `amount` | float | Monetary transaction amount (> 0) |
| 2 | `transaction_hour` | int | Hour of day (0–23) |
| 3 | `transaction_frequency` | int | Recent transaction count in sliding window |
| 4 | `is_new_device` | int | Binary flag (1 if unrecognized device) |
| 5 | `is_new_location` | int | Binary flag (1 if new geolocation/IP) |
| 6 | `amount_to_avg_ratio` | float | Ratio of transaction amount to user baseline average |
| 7 | `account_age_days` | int | Account age in days (default: 30) |
| 8 | `failed_attempts` | int | Recent failed authentication attempts (default: 0) |
| 9 | `is_night_transaction` | int | Derived flag: 1 if hour in `[0, 5]` |
| 10 | `high_velocity_flag` | int | Derived flag: 1 if `transaction_frequency >= 5` |
| 11 | `device_location_risk` | int | Derived interaction: 1 if both new device and new location |

## 3. Model Comparison & Evaluation Results (Measured)
Executed via `python3 -m ml.training.train` (seed `42`):

| Model Candidate | Precision (Val) | Recall (Val) | F1 (Val) | PR-AUC (Val) | ROC-AUC (Val) | Avg Latency (ms) |
|---|---|---|---|---|---|---|
| Logistic Regression (Baseline) | 0.8769 | 1.0000 | 0.9344 | 0.9949 | 0.9999 | 0.00119 ms |
| **Random Forest (Selected `v1`)** | **1.0000** | **0.9825** | **0.9912** | **1.0000** | **1.0000** | **0.00421 ms** |
| HistGradientBoosting (LightGBM-equiv) | 1.0000 | 0.9825 | 0.9912 | 0.9997 | 1.0000 | 0.00548 ms |

**Held-Out Test Metrics (`random_forest` v1):**
- Precision: `1.0000` | Recall: `1.0000` | F1-Score: `1.0000` | PR-AUC: `1.0000` | ROC-AUC: `1.0000`
- Confusion Matrix: `TN=2949, FP=0, FN=0, TP=51`
- Artifact SHA-256 Checksum: `1d88ecdc97e38c9dd5c16eed4a122240decdb63c8cea01c36d1e0022122e8e1c`

## 4. Retraining & Model Governance
1. Run `python3 -m ml.training.train` to train candidates and generate new artifacts.
2. Inspect `ml/artifacts/v1/metadata.json` for evaluation metrics.
3. Only artifacts with `"approved_for_serving": true` and valid SHA-256 checksums are served by `FraudModelRegistry`.
