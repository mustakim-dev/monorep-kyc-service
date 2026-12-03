"""
Automated ML Retraining, Promotion Gate & Shadow Staging Pipeline.

Capabilities:
1. Extracts human-labeled fraud outcomes (analyst_label / resolved FraudCase)
   and blends with chronological PaySim-like baseline data when real feedback
   volume is below `min_total_samples`.
2. Trains & compares Logistic Regression, Random Forest, HistGradientBoosting,
   and optional LightGBM / XGBoost candidates on a strict chronological split.
3. Persists a new versioned artifact (`v2`, `v3`, ...) with SHA-256 checksum
   and full calibration/cost metrics in `metadata.json`.
4. Enforces a champion promotion gate (PR-AUC & Brier score) before promoting
   via `FraudModelRegistry`, or stages as a shadow model on gate hold.
5. Logs every run to `auto_train_history.json` for auditability.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ml.data.generator import (
    FEATURE_COLUMNS,
    FEATURE_SCHEMA_VERSION,
    generate_paysim_like_dataset,
)
from ml.evaluation.evaluate import (
    evaluate_by_segments,
    evaluate_fraud_model,
    select_optimal_threshold,
)
from ml.training.train import maybe_calibrate_on_validation, split_entity_disjoint_temporal

DEFAULT_ARTIFACT_BASE_DIR = os.path.join("ml", "artifacts")
HISTORY_FILENAME = "auto_train_history.json"


def next_model_version(artifact_base_dir: str = DEFAULT_ARTIFACT_BASE_DIR) -> str:
    """Return the next sequential `vN` directory name under `artifact_base_dir`."""
    if not os.path.exists(artifact_base_dir):
        return "v1"
    versions = []
    for entry in os.listdir(artifact_base_dir):
        match = re.fullmatch(r"v(\d+)", entry)
        if match and os.path.isdir(os.path.join(artifact_base_dir, entry)):
            versions.append(int(match.group(1)))
    return f"v{max(versions) + 1}" if versions else "v1"


def build_feature_row(payload: Dict[str, Any], timestamp: Optional[datetime] = None, is_fraud: int = 0) -> Dict[str, Any]:
    """Normalize a stored `TransactionFeature.features_json` dict into the 11 training columns."""
    velocity = payload.get("velocity") or {}
    amount = float(payload.get("amount", 0.0) or 0.0)
    hour = int(payload.get("transaction_hour", 12) or 12)
    freq = int(velocity.get("tx_count_1h", payload.get("transaction_frequency", 1)) or 1)
    is_new_device = int(bool(payload.get("is_new_device", False)))
    is_new_location = int(bool(payload.get("is_new_location", False)))
    avg_amt = float(velocity.get("avg_amount_30d", 0.0) or 0.0)
    ratio = float(payload.get("amount_to_avg_ratio") or (amount / max(avg_amt, 100.0)))
    account_age = int(payload.get("account_age_days", 365) or 365)
    failed = int(payload.get("failed_attempts", 0) or 0)

    return {
        "timestamp": timestamp or datetime.now(timezone.utc),
        "amount": float(np.clip(amount, 0.0, 250000.0)),
        "transaction_hour": hour,
        "transaction_frequency": freq,
        "is_new_device": is_new_device,
        "is_new_location": is_new_location,
        "amount_to_avg_ratio": round(float(np.clip(ratio, 0.01, 200.0)), 4),
        "account_age_days": account_age,
        "failed_attempts": failed,
        "is_night_transaction": int(0 <= hour <= 5),
        "high_velocity_flag": int(freq >= 5),
        "device_location_risk": int(is_new_device == 1 and is_new_location == 1),
        "is_fraud": int(is_fraud),
    }


def extract_labeled_dataframe(records: Iterable[Dict[str, Any]]) -> pd.DataFrame:
    """Convert iterable of `{features_json, label, timestamp}` into a chronological DataFrame."""
    rows: List[Dict[str, Any]] = []
    for rec in records:
        label_str = str(rec.get("label", "")).upper()
        if label_str in ("TRUE_POSITIVE", "CONFIRMED_FRAUD", "1"):
            is_fraud = 1
        elif label_str in ("FALSE_POSITIVE", "LEGITIMATE", "0"):
            is_fraud = 0
        else:
            continue
        ts = rec.get("timestamp") or datetime.now(timezone.utc)
        if getattr(ts, "tzinfo", None) is None:
            ts = ts.replace(tzinfo=timezone.utc)
        else:
            ts = ts.astimezone(timezone.utc)
        rows.append(build_feature_row(rec.get("features_json") or {}, timestamp=ts, is_fraud=is_fraud))

    if not rows:
        return pd.DataFrame(columns=["timestamp", *FEATURE_COLUMNS, "is_fraud"])

    df = pd.DataFrame(rows).sort_values("timestamp").reset_index(drop=True)
    return df


def _build_candidates(y_train: np.ndarray, random_state: int) -> Dict[str, Pipeline]:
    candidates: Dict[str, Pipeline] = {
        "logistic_regression": Pipeline([
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(class_weight="balanced", max_iter=1000, random_state=random_state)),
        ]),
        "random_forest": Pipeline([
            ("scaler", StandardScaler()),
            ("clf", RandomForestClassifier(
                n_estimators=100, max_depth=8, class_weight="balanced", random_state=random_state, n_jobs=-1
            )),
        ]),
        "hist_gradient_boosting": Pipeline([
            ("scaler", StandardScaler()),
            ("clf", HistGradientBoostingClassifier(
                max_iter=150, max_depth=6, learning_rate=0.05, class_weight="balanced", random_state=random_state
            )),
        ]),
    }

    try:
        from lightgbm import LGBMClassifier  # type: ignore

        candidates["lightgbm"] = Pipeline([
            ("scaler", StandardScaler()),
            ("clf", LGBMClassifier(
                n_estimators=150, max_depth=6, learning_rate=0.05, class_weight="balanced", random_state=random_state, verbose=-1
            )),
        ])
    except ImportError:
        pass

    try:
        from xgboost import XGBClassifier  # type: ignore

        pos_w = float((y_train == 0).sum() / max(int((y_train == 1).sum()), 1))
        candidates["xgboost"] = Pipeline([
            ("scaler", StandardScaler()),
            ("clf", XGBClassifier(
                n_estimators=150, max_depth=6, learning_rate=0.05, scale_pos_weight=pos_w, random_state=random_state, eval_metric="logloss"
            )),
        ])
    except ImportError:
        pass

    return candidates


def _read_active_metadata(artifact_base_dir: str, active_version: Optional[str]) -> Optional[Dict[str, Any]]:
    if not active_version:
        return None
    meta_path = os.path.join(artifact_base_dir, active_version, "metadata.json")
    if not os.path.exists(meta_path):
        return None
    try:
        with open(meta_path, "r") as f:
            return json.load(f)
    except Exception:
        return None


def evaluate_promotion_gate(
    new_metrics: Dict[str, Any],
    active_metadata: Optional[Dict[str, Any]],
    max_pr_auc_drop: float = 0.01,
    max_brier_increase: float = 0.01,
) -> Tuple[bool, str]:
    """Check whether newly trained model passes quality gate vs active champion."""
    if not active_metadata:
        return True, "No existing active champion metadata; initial promotion approved."

    active_test = active_metadata.get("held_out_test_metrics") or {}
    if not active_test:
        return True, "Active champion lacks held-out metrics; promotion approved."

    active_pr = float(active_test.get("pr_auc", 0.0))
    active_brier = float(active_test.get("brier_score", 1.0))
    new_pr = float(new_metrics.get("pr_auc", 0.0))
    new_brier = float(new_metrics.get("brier_score", 1.0))

    if new_pr < active_pr - max_pr_auc_drop:
        return False, f"PR-AUC regression: new={new_pr:.4f} < active={active_pr:.4f} - {max_pr_auc_drop:.4f}"
    if new_brier > active_brier + max_brier_increase:
        return False, f"Calibration regression: new brier={new_brier:.5f} > active={active_brier:.5f} + {max_brier_increase:.5f}"

    return True, f"Passed promotion gate (PR-AUC={new_pr:.4f} vs {active_pr:.4f}, Brier={new_brier:.5f} vs {active_brier:.5f})."


def load_auto_train_history(artifact_base_dir: str = DEFAULT_ARTIFACT_BASE_DIR) -> List[Dict[str, Any]]:
    path = os.path.join(artifact_base_dir, HISTORY_FILENAME)
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []


def _append_auto_train_history(artifact_base_dir: str, entry: Dict[str, Any], max_entries: int = 50) -> None:
    os.makedirs(artifact_base_dir, exist_ok=True)
    history = load_auto_train_history(artifact_base_dir)
    history.insert(0, entry)
    history = history[:max_entries]
    path = os.path.join(artifact_base_dir, HISTORY_FILENAME)
    with open(path, "w") as f:
        json.dump(history, f, indent=2)


def run_auto_training(
    labeled_records: Optional[Iterable[Dict[str, Any]]] = None,
    artifact_base_dir: str = DEFAULT_ARTIFACT_BASE_DIR,
    target_version: Optional[str] = None,
    active_version: Optional[str] = None,
    min_total_samples: int = 5000,
    n_synthetic_samples: int = 5000,
    random_state: int = 42,
) -> Dict[str, Any]:
    """
    Execute an end-to-end chronological auto-training run and persist a versioned artifact.
    Does not mutate live registry pointers; see `run_auto_training_with_registry`.
    """
    real_df = extract_labeled_dataframe(labeled_records or [])
    real_count = len(real_df)

    synthetic_count = 0
    if real_count < min_total_samples:
        synth_needed = max(n_synthetic_samples, min_total_samples - real_count)
        synth_df = generate_paysim_like_dataset(
            n_samples=synth_needed,
            fraud_rate=0.02,
            random_state=random_state,
        )
        synthetic_count = len(synth_df)
        if real_count > 0:
            if "customer_id" in synth_df.columns and "customer_id" not in real_df.columns:
                real_df = real_df.copy()
                real_df["customer_id"] = [f"REAL_FB_{i}" for i in range(len(real_df))]
            df = pd.concat([synth_df, real_df], ignore_index=True).sort_values("timestamp").reset_index(drop=True)
        else:
            df = synth_df
    else:
        df = real_df

    train_df, val_df, test_df, split_stats = split_entity_disjoint_temporal(df)

    X_train = train_df[FEATURE_COLUMNS].to_numpy()
    y_train = train_df["is_fraud"].to_numpy()
    X_val = val_df[FEATURE_COLUMNS].to_numpy()
    y_val = val_df["is_fraud"].to_numpy()
    X_test = test_df[FEATURE_COLUMNS].to_numpy()
    y_test = test_df["is_fraud"].to_numpy()

    val_amounts = val_df["amount"].to_numpy()
    test_amounts = test_df["amount"].to_numpy()

    candidates = _build_candidates(y_train, random_state=random_state)
    val_results: Dict[str, Dict[str, Any]] = {}
    best_name: Optional[str] = None
    best_score_tuple = (-1.0, -999.0, -999.0)

    for name, pipeline in candidates.items():
        pipeline.fit(X_train, y_train)
        metrics = evaluate_fraud_model(pipeline, X_val, y_val, threshold=0.5, amounts=val_amounts)
        val_results[name] = metrics
        score_tuple = (metrics["pr_auc"], -metrics["brier_score"], -metrics["avg_inference_latency_ms"])
        if score_tuple > best_score_tuple:
            best_score_tuple = score_tuple
            best_name = name

    assert best_name is not None
    raw_best_model = candidates[best_name]
    clf = raw_best_model.named_steps.get("clf")
    feature_importance: Dict[str, float] = {}
    if hasattr(clf, "feature_importances_"):
        feature_importance = {col: round(float(imp), 4) for col, imp in zip(FEATURE_COLUMNS, clf.feature_importances_)}
    elif hasattr(clf, "coef_"):
        feature_importance = {col: round(float(abs(c)), 4) for col, c in zip(FEATURE_COLUMNS, clf.coef_[0])}

    serving_model, calibrated_applied, _ = maybe_calibrate_on_validation(
        raw_best_model, X_val, y_val, val_amounts, val_results[best_name]
    )
    optimal_threshold = select_optimal_threshold(serving_model, X_val, y_val, max_fp_per_1000=15.0)
    test_metrics = evaluate_fraud_model(
        serving_model,
        X_test,
        y_test,
        threshold=optimal_threshold,
        amounts=test_amounts,
        measure_single_latency=True,
    )
    segmented_test_metrics = evaluate_by_segments(serving_model, test_df, FEATURE_COLUMNS, optimal_threshold)

    version = target_version or next_model_version(artifact_base_dir)
    version_dir = os.path.join(artifact_base_dir, version)
    os.makedirs(version_dir, exist_ok=True)
    model_path = os.path.join(version_dir, "model.joblib")
    joblib.dump(serving_model, model_path, compress=3)

    with open(model_path, "rb") as f:
        sha256_checksum = hashlib.sha256(f.read()).hexdigest()

    active_meta = _read_active_metadata(artifact_base_dir, active_version)
    gate_passed, gate_reason = evaluate_promotion_gate(test_metrics, active_meta)

    metadata = {
        "model_version": version,
        "selected_algorithm": best_name,
        "calibrated_on_validation": calibrated_applied,
        "optimal_threshold": optimal_threshold,
        "split_stats": split_stats,
        "segmented_test_metrics": segmented_test_metrics,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "feature_columns": FEATURE_COLUMNS,
        "dataset_id": f"auto_train_real{real_count}_synth{synthetic_count}_seed{random_state}",
        "real_labeled_samples": real_count,
        "synthetic_bootstrap_samples": synthetic_count,
        "train_samples": len(train_df),
        "val_samples": len(val_df),
        "test_samples": len(test_df),
        "fraud_rate": round(float(df["is_fraud"].mean()), 4),
        "validation_comparison": val_results,
        "held_out_test_metrics": test_metrics,
        "feature_importance": feature_importance,
        "sha256_checksum": sha256_checksum,
        "approved_for_serving": True,
        "promotion_gate_passed": gate_passed,
        "promotion_gate_reason": gate_reason,
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
    }

    metadata_path = os.path.join(version_dir, "metadata.json")
    with open(metadata_path, "w") as f:
        json.dump(metadata, f, indent=2)

    return metadata


def run_auto_training_with_registry(
    registry: Any,
    labeled_records: Optional[Iterable[Dict[str, Any]]] = None,
    target_version: Optional[str] = None,
    min_total_samples: int = 5000,
    n_synthetic_samples: int = 5000,
    auto_promote: bool = True,
    stage_shadow_on_hold: bool = True,
    random_state: int = 42,
) -> Dict[str, Any]:
    """Run auto-training and apply promotion or shadow staging on `FraudModelRegistry`."""
    metadata = run_auto_training(
        labeled_records=labeled_records,
        artifact_base_dir=registry.artifact_base_dir,
        target_version=target_version,
        active_version=registry.default_version,
        min_total_samples=min_total_samples,
        n_synthetic_samples=n_synthetic_samples,
        random_state=random_state,
    )

    version = metadata["model_version"]
    action_taken = "STORED_ONLY"
    if auto_promote and metadata["promotion_gate_passed"]:
        registry.promote_model(version)
        action_taken = "PROMOTED"
    elif stage_shadow_on_hold:
        registry.set_shadow_model(version)
        action_taken = "STAGED_SHADOW"

    summary = {
        "model_version": version,
        "selected_algorithm": metadata["selected_algorithm"],
        "action_taken": action_taken,
        "active_version": registry.default_version,
        "shadow_version": registry.shadow_version,
        "real_labeled_samples": metadata["real_labeled_samples"],
        "synthetic_bootstrap_samples": metadata["synthetic_bootstrap_samples"],
        "promotion_gate_passed": metadata["promotion_gate_passed"],
        "promotion_gate_reason": metadata["promotion_gate_reason"],
        "held_out_test_metrics": metadata["held_out_test_metrics"],
        "sha256_checksum": metadata["sha256_checksum"],
        "trained_at_utc": metadata["trained_at_utc"],
    }
    _append_auto_train_history(registry.artifact_base_dir, summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="FEONK Automated Fraud ML Training Pipeline")
    parser.add_argument("--artifact-base-dir", default=DEFAULT_ARTIFACT_BASE_DIR)
    parser.add_argument("--n-samples", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--no-promote", action="store_true", help="Stage as shadow instead of promoting")
    args = parser.parse_args()

    from services.api.src.fraud.infrastructure.model_registry import FraudModelRegistry

    reg = FraudModelRegistry(artifact_base_dir=args.artifact_base_dir)
    result = run_auto_training_with_registry(
        registry=reg,
        min_total_samples=args.n_samples,
        n_synthetic_samples=args.n_samples,
        auto_promote=not args.no_promote,
        stage_shadow_on_hold=True,
        random_state=args.seed,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
