# FEONK Fraud Detection — Testing & Quality Guide

## 1. Automated Test Suites
| Suite | File | Scope |
|---|---|---|
| **Feature & Validation Unit Tests** | `tests/unit/test_fraud_features.py` | Feature ordering, derived signals, NaN/Inf/negative amount rejections |
| **Model & Registry Unit Tests** | `tests/unit/test_fraud_model.py` | SHA-256 checksum checks, missing/unapproved artifacts, probability bounds, thresholds |
| **API Integration Tests** | `tests/api/test_fraud_api.py` | `/fraud/score` & `/api/v1/fraud/score` high/low risk, DB persistence, 422/400 errors |
| **ML Pipeline Tests** | `tests/ml/test_fraud_training.py` | Reproducible training with fixed seed, metric generation, artifact creation |

## 2. Running Tests & Coverage

```bash
# Run all Fraud Detection tests
python3 -m pytest tests/unit/test_fraud_*.py tests/api/test_fraud_api.py tests/ml/test_fraud_training.py -v

# Run full repository suite with Fraud module coverage report
python3 -m pytest tests --cov=services/api/src/fraud --cov=services/api/src/api/v1/fraud --cov-report=term-missing -v
```
