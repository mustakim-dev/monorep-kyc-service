import os
import json
from ml.training.train import train_and_evaluate


def test_ml_training_pipeline_reproducible(tmp_path):
    out_dir_1 = tmp_path / "run1"
    out_dir_2 = tmp_path / "run2"

    meta1 = train_and_evaluate(n_samples=1000, artifact_dir=str(out_dir_1), random_state=42)
    meta2 = train_and_evaluate(n_samples=1000, artifact_dir=str(out_dir_2), random_state=42)

    assert (out_dir_1 / "model.joblib").exists()
    assert (out_dir_1 / "metadata.json").exists()
    assert meta1["held_out_test_metrics"]["pr_auc"] == meta2["held_out_test_metrics"]["pr_auc"]
    assert meta1["held_out_test_metrics"]["roc_auc"] == meta2["held_out_test_metrics"]["roc_auc"]
    assert meta1["selected_algorithm"] in ["logistic_regression", "random_forest", "hist_gradient_boosting"]
    assert meta1["approved_for_serving"] is True
