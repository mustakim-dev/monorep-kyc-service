# FEONK — AI & ML Governance Assessment

**Audit Date:** 2026-11-30  
**Scope:** `services/api/src/fraud/*`, `ml/*`, `services/api/src/core/ocr_engine.py`, `services/api/src/core/risk_engine.py`, `services/api/src/core/forensics.py`

---

## 1. Separation of Concerns (Verified)

| Capability | Engine Type | Source | Human Override / Gate |
|---|---|---|---|
| **Regulatory KYC Rules** | Deterministic | `core/validation_rules.py`, `kyb/bo_engine.py`, `kyb/validators.py` | Enforced in code; cannot be bypassed by ML |
| **KYC Risk Scoring** | Deterministic weighted rules (0–100) | `core/risk_engine.py` | Four-Eyes dual approval (`score >= 60` or PEP) in `applications.py` |
| **Document OCR** | Tesseract LSTM + Regex parser | `core/ocr_engine.py` | Feeds verification & human review; never auto-approves |
| **Document Forensics** | Deterministic EXIF/binary/aspect ratio | `core/forensics.py` | Adds +50 penalty & routes to manual review |
| **Transaction Fraud Scoring** | Supervised ML (`RandomForestClassifier` v1) | `services/api/src/fraud/*`, `ml/artifacts/v1/` | Persists `fraud_assessments` for analyst action; **does not auto-approve KYC** |

---

## 2. ML Model Governance Findings (`fraud` v1)

- **Strengths (Verified in Code):**
  - **Model Provenance & Integrity:** `FraudModelRegistry` (`model_registry.py`) enforces `approved_for_serving == true` and verifies `SHA-256` checksum of `model.joblib` before loading (`CorruptModelArtifactError` / HTTP 503 on mismatch).
  - **Versioned Feature Schema:** 11 deterministic features (`features.py`), `feature_schema_version: "v1"`, `model_version: "v1"`.
  - **Explainability:** Returns top contributing `risk_factors` and persists `features_snapshot` in `fraud_assessments`.
  - **Reproducibility:** `ml/training/train.py` & `tests/ml/test_fraud_training.py` verified deterministic training.
- **Gaps (Required Before Production):**
  1. **Synthetic Training Dataset Only:** `ml/artifacts/v1/metadata.json` records `dataset_id: "paysim_synthetic_n20000_seed42"` with `1.0` precision/recall/ROC-AUC on held-out synthetic split. Must be retrained and calibrated on real anonymized/partner production transaction data before live fraud blocking.
  2. **No Drift Detection / PSI Monitoring:** No scheduled Population Stability Index (PSI) or feature distribution drift job comparing live `fraud_assessments.features_snapshot` against training baselines.
  3. **No Human Override / Feedback Loop Endpoint:** Analysts cannot record `true_positive` / `false_positive` dispositions on `fraud_assessments` to compute live FPR/FNR and retrain.
  4. **No Bias / Fairness Evaluation:** No segmented error-rate evaluation across customer demographics/regions.
