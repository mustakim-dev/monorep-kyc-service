"""
Reproducible ML Training Pipeline for Transaction Fraud Detection.
1. Generates chronological synthetic PaySim-like transaction dataset.
2. Splits strictly chronologically (70% train, 15% val, 15% test) to prevent temporal leakage.
3. Fits StandardScaler strictly on training data inside sklearn Pipelines.
4. Evaluates Logistic Regression, Random Forest, and HistGradientBoosting (LightGBM-equivalent).
5. Saves best candidate artifact (model.joblib) with SHA-256 checksum and metadata.json.
"""
import os
import json
import hashlib
from datetime import datetime, timezone
import joblib
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier

from ml.data.generator import (
    generate_paysim_like_dataset,
    FEATURE_COLUMNS,
    FEATURE_SCHEMA_VERSION,
)
from ml.evaluation.evaluate import evaluate_fraud_model

ARTIFACT_DIR = os.path.join("ml", "artifacts", "v1")


def train_and_evaluate(
    n_samples: int = 20000,
    artifact_dir: str = ARTIFACT_DIR,
    random_state: int = 42,
) -> dict:
    """Execute full reproducible training, comparison, and artifact persistence."""
    df = generate_paysim_like_dataset(n_samples=n_samples, fraud_rate=0.02, random_state=random_state)

    # Chronological split: 70% train, 15% validation, 15% test
    n = len(df)
    train_end = int(n * 0.70)
    val_end = int(n * 0.85)

    train_df = df.iloc[:train_end]
    val_df = df.iloc[train_end:val_end]
    test_df = df.iloc[val_end:]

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

    val_results = {}
    best_name = None
    best_pr_auc = -1.0

    for name, pipeline in candidates.items():
        pipeline.fit(X_train, y_train)
        metrics = evaluate_fraud_model(pipeline, X_val, y_val, threshold=0.5)
        val_results[name] = metrics
        if metrics["pr_auc"] > best_pr_auc:
            best_pr_auc = metrics["pr_auc"]
            best_name = name

    best_model = candidates[best_name]
    test_metrics = evaluate_fraud_model(best_model, X_test, y_test, threshold=0.5)

    # Persist model artifact
    os.makedirs(artifact_dir, exist_ok=True)
    model_path = os.path.join(artifact_dir, "model.joblib")
    joblib.dump(best_model, model_path, compress=3)

    with open(model_path, "rb") as f:
        sha256_checksum = hashlib.sha256(f.read()).hexdigest()

    metadata = {
        "model_version": "v1",
        "selected_algorithm": best_name,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "feature_columns": FEATURE_COLUMNS,
        "dataset_id": f"paysim_synthetic_n{n_samples}_seed{random_state}",
        "train_samples": len(train_df),
        "val_samples": len(val_df),
        "test_samples": len(test_df),
        "fraud_rate": round(float(df["is_fraud"].mean()), 4),
        "validation_comparison": val_results,
        "held_out_test_metrics": test_metrics,
        "sha256_checksum": sha256_checksum,
        "approved_for_serving": True,
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
    }

    metadata_path = os.path.join(artifact_dir, "metadata.json")
    with open(metadata_path, "w") as f:
        json.dump(metadata, f, indent=2)

    return metadata


if __name__ == "__main__":
    meta = train_and_evaluate()
    print(f"Selected Model: {meta['selected_algorithm']} (v1)")
    print("Validation Comparison:", json.dumps(meta["validation_comparison"], indent=2))
    print("Held-out Test Metrics:", json.dumps(meta["held_out_test_metrics"], indent=2))
    print(f"Artifact Checksum: {meta['sha256_checksum']}")
