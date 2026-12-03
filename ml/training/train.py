"""
Reproducible ML Training Pipeline for Transaction Fraud Detection.
1. Loads external labeled CSV dataset (if provided) or generates chronological PaySim-like dataset.
2. Splits strictly chronologically AND entity-disjoint (`customer_id`) so no entity leaks
   between train, validation, and held-out test sets.
3. Fits StandardScaler strictly on training data inside sklearn Pipelines.
4. Compares Logistic Regression, Random Forest, HistGradientBoosting, and optional LightGBM/XGBoost.
5. Fits post-hoc probability calibration (Platt/sigmoid) on validation data only if ECE/Brier improves,
   tunes operational threshold on validation data only, and evaluates untouched test set once.
6. Records single-request p50/p95/p99 latency, artifact size, model load time, calibration curve,
   and segmented test performance.
"""
import argparse
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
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

ARTIFACT_DIR = os.path.join("ml", "artifacts", "v1")


def split_entity_disjoint_temporal(
    df: pd.DataFrame,
    train_frac: float = 0.70,
    val_frac: float = 0.15,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, Dict[str, int]]:
    """
    Split chronologically and purge overlapping `customer_id` entities from
    validation and test sets to prevent entity-level target leakage.
    """
    if not 0 < train_frac < 1 or not 0 < val_frac < 1 or train_frac + val_frac >= 1:
        raise ValueError("train_frac and val_frac must be positive and sum to less than 1")
    if "timestamp" not in df.columns:
        raise ValueError("Leakage-resistant temporal splits require a timestamp column")
    has_entity_id = "customer_id" in df.columns
    if has_entity_id and df["customer_id"].isna().any():
        raise ValueError("customer_id cannot be null in a leakage-resistant split")

    df = df.sort_values("timestamp").reset_index(drop=True)
    n = len(df)
    if n < 100:
        raise ValueError("At least 100 rows are required for temporal train/validation/test splits")
    train_end = int(n * train_frac)
    val_end = int(n * (train_frac + val_frac))

    train_df = df.iloc[:train_end].copy()
    val_df = df.iloc[train_end:val_end].copy()
    test_df = df.iloc[val_end:].copy()

    purged_val = 0
    purged_test = 0
    if has_entity_id:
        train_entities = set(train_df["customer_id"])
        val_mask = ~val_df["customer_id"].isin(train_entities)
        purged_val = int((~val_mask).sum())
        val_df = val_df.loc[val_mask].copy()

        seen_entities = train_entities | set(val_df["customer_id"])
        test_mask = ~test_df["customer_id"].isin(seen_entities)
        purged_test = int((~test_mask).sum())
        test_df = test_df.loc[test_mask].copy()

    for split_name, split_df in (("train", train_df), ("validation", val_df), ("test", test_df)):
        if len(split_df) < 20 or split_df["is_fraud"].nunique() != 2:
            raise ValueError(
                f"Leakage-resistant {split_name} split is unusable after entity purging "
                f"({len(split_df)} rows, {split_df['is_fraud'].nunique()} label class(es)); "
                "provide more data or adjust the temporal cohort design"
            )

    if has_entity_id:
        entity_sets = [set(part["customer_id"]) for part in (train_df, val_df, test_df)]
        if any(entity_sets[i] & entity_sets[j] for i in range(3) for j in range(i + 1, 3)):
            raise AssertionError("Internal error: customer_id overlap remains between data splits")

    return train_df, val_df, test_df, {
        "entity_disjoint_applied": has_entity_id,
        "purged_val_overlap_rows": purged_val,
        "purged_test_overlap_rows": purged_test,
    }


def maybe_calibrate_on_validation(
    model: Any,
    X_val: np.ndarray,
    y_val: np.ndarray,
    val_amounts: np.ndarray,
    raw_val_metrics: Dict[str, Any],
) -> Tuple[Any, bool, Dict[str, Any]]:
    """
    Fit sigmoid post-hoc calibration strictly on validation data if it improves Brier/ECE
    without degrading PR-AUC.
    """
    if len(np.unique(y_val)) < 2 or len(y_val) < 50:
        return model, False, raw_val_metrics

    try:
        from sklearn.frozen import FrozenEstimator  # type: ignore

        calibrator = CalibratedClassifierCV(FrozenEstimator(model), method="sigmoid")
    except ImportError:
        calibrator = CalibratedClassifierCV(model, method="sigmoid", cv="prefit")

    calibrator.fit(X_val, y_val)
    cal_metrics = evaluate_fraud_model(calibrator, X_val, y_val, threshold=0.5, amounts=val_amounts)

    improved_cal = (
        cal_metrics["brier_score"] < raw_val_metrics["brier_score"]
        and cal_metrics["expected_calibration_error"] <= raw_val_metrics["expected_calibration_error"]
        and cal_metrics["pr_auc"] >= raw_val_metrics["pr_auc"] - 0.005
    )
    if improved_cal:
        return calibrator, True, cal_metrics
    return model, False, raw_val_metrics


def train_and_evaluate(
    n_samples: int = 20000,
    artifact_dir: str = ARTIFACT_DIR,
    random_state: int = 42,
    dataset_path: Optional[str] = None,
    dataset_format: str = "auto",
    identity_path: Optional[str] = None,
    max_rows: Optional[int] = None,
) -> dict:
    """Execute full reproducible training, comparison, calibration, and artifact persistence."""
    dataset_provenance: Dict[str, Any] = {
        "dataset_name": "FEONK Synthetic PaySim-Inspired",
        "dataset_version": "v2-entity-drift",
        "license_terms": "Internal synthetic benchmark",
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "unmapped_features": [],
    }
    if dataset_path:
        fmt = dataset_format
        if fmt == "auto":
            fmt = "ieee_cis" if "train_transaction" in os.path.basename(dataset_path).lower() else "feonk_csv"
        if fmt == "ieee_cis":
            from ml.data.ieee_cis_adapter import load_ieee_cis_as_feonk

            df, dataset_provenance = load_ieee_cis_as_feonk(
                transaction_csv_path=dataset_path,
                identity_csv_path=identity_path,
                max_rows=max_rows,
            )
        else:
            df = pd.read_csv(dataset_path, nrows=max_rows)
            if "timestamp" in df.columns:
                df = df.sort_values("timestamp").reset_index(drop=True)
            dataset_provenance = {
                "dataset_name": os.path.basename(dataset_path),
                "dataset_version": "external-feonk-csv",
                "license_terms": "Provided external FEONK-schema dataset",
                "feature_schema_version": FEATURE_SCHEMA_VERSION,
                "unmapped_features": [],
            }
    else:
        df = generate_paysim_like_dataset(n_samples=n_samples, fraud_rate=0.02, random_state=random_state)

    train_df, val_df, test_df, split_stats = split_entity_disjoint_temporal(df)

    X_train = train_df[FEATURE_COLUMNS].to_numpy()
    y_train = train_df["is_fraud"].to_numpy()

    X_val = val_df[FEATURE_COLUMNS].to_numpy()
    y_val = val_df["is_fraud"].to_numpy()

    X_test = test_df[FEATURE_COLUMNS].to_numpy()
    y_test = test_df["is_fraud"].to_numpy()

    candidates = {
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
            ("clf", LGBMClassifier(n_estimators=150, max_depth=6, learning_rate=0.05, class_weight="balanced", random_state=random_state, verbose=-1)),
        ])
    except ImportError:
        pass

    try:
        from xgboost import XGBClassifier  # type: ignore
        pos_w = float((y_train == 0).sum() / max(int((y_train == 1).sum()), 1))
        candidates["xgboost"] = Pipeline([
            ("scaler", StandardScaler()),
            ("clf", XGBClassifier(n_estimators=150, max_depth=6, learning_rate=0.05, scale_pos_weight=pos_w, random_state=random_state, eval_metric="logloss")),
        ])
    except ImportError:
        pass

    val_amounts = val_df["amount"].to_numpy()
    test_amounts = test_df["amount"].to_numpy()
    val_results = {}
    best_name = None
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
    feature_importance = {}
    if hasattr(clf, "feature_importances_"):
        feature_importance = {col: round(float(imp), 4) for col, imp in zip(FEATURE_COLUMNS, clf.feature_importances_)}
    elif hasattr(clf, "coef_"):
        feature_importance = {col: round(float(abs(c)), 4) for col, c in zip(FEATURE_COLUMNS, clf.coef_[0])}

    # Post-hoc validation-only calibration & operational threshold selection
    serving_model, calibrated_applied, post_cal_val_metrics = maybe_calibrate_on_validation(
        raw_best_model, X_val, y_val, val_amounts, val_results[best_name]
    )
    optimal_threshold = select_optimal_threshold(serving_model, X_val, y_val, max_fp_per_1000=15.0)

    # Evaluate untouched held-out test set ONCE after selection, calibration, and threshold tuning
    test_metrics = evaluate_fraud_model(
        serving_model,
        X_test,
        y_test,
        threshold=optimal_threshold,
        amounts=test_amounts,
        measure_single_latency=True,
    )
    segmented_test_metrics = evaluate_by_segments(serving_model, test_df, FEATURE_COLUMNS, optimal_threshold)

    # Persist model artifact & measure footprint + cold load time
    os.makedirs(artifact_dir, exist_ok=True)
    model_path = os.path.join(artifact_dir, "model.joblib")
    joblib.dump(serving_model, model_path, compress=3)

    artifact_size_kb = round(os.path.getsize(model_path) / 1024.0, 2)
    t_load = time.perf_counter()
    _ = joblib.load(model_path)
    model_load_time_ms = round((time.perf_counter() - t_load) * 1000.0, 2)

    with open(model_path, "rb") as f:
        sha256_checksum = hashlib.sha256(f.read()).hexdigest()

    metadata = {
        "model_version": "v1",
        "selected_algorithm": best_name,
        "calibrated_on_validation": calibrated_applied,
        "optimal_threshold": optimal_threshold,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "feature_columns": FEATURE_COLUMNS,
        "dataset_id": os.path.basename(dataset_path) if dataset_path else f"paysim_synthetic_n{n_samples}_seed{random_state}",
        "dataset_provenance": dataset_provenance,
        "train_samples": len(train_df),
        "val_samples": len(val_df),
        "test_samples": len(test_df),
        "split_stats": split_stats,
        "fraud_rate": round(float(df["is_fraud"].mean()), 4),
        "artifact_size_kb": artifact_size_kb,
        "model_load_time_ms": model_load_time_ms,
        "validation_comparison": val_results,
        "post_calibration_val_metrics": post_cal_val_metrics,
        "held_out_test_metrics": test_metrics,
        "segmented_test_metrics": segmented_test_metrics,
        "feature_importance": feature_importance,
        "sha256_checksum": sha256_checksum,
        "approved_for_serving": True,
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
    }

    metadata_path = os.path.join(artifact_dir, "metadata.json")
    with open(metadata_path, "w") as f:
        json.dump(metadata, f, indent=2)

    return metadata


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="FEONK Fraud ML Training & Evaluation")
    parser.add_argument("--dataset-path", default=None, help="Optional CSV path with labeled transactions")
    parser.add_argument("--dataset-format", default="auto", choices=["auto", "feonk_csv", "ieee_cis"])
    parser.add_argument("--identity-path", default=None, help="Optional IEEE-CIS train_identity.csv path")
    parser.add_argument("--max-rows", type=int, default=None, help="Optional row cap for fast benchmarking")
    parser.add_argument("--n-samples", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    meta = train_and_evaluate(
        n_samples=args.n_samples,
        random_state=args.seed,
        dataset_path=args.dataset_path,
        dataset_format=args.dataset_format,
        identity_path=args.identity_path,
        max_rows=args.max_rows,
    )
    print(f"Selected Model: {meta['selected_algorithm']} (v1) | calibrated={meta['calibrated_on_validation']} | threshold={meta['optimal_threshold']}")
    print(f"Artifact Size: {meta['artifact_size_kb']} KB | Load Time: {meta['model_load_time_ms']} ms")
    print("Split Stats:", json.dumps(meta["split_stats"]))
    print("Held-out Test Metrics:", json.dumps(meta["held_out_test_metrics"], indent=2))
    print("Segmented Test Metrics:", json.dumps(meta["segmented_test_metrics"], indent=2))
    print(f"Artifact Checksum: {meta['sha256_checksum']}")
