import os
import json
import pytest

from ml.data.generator import generate_paysim_like_dataset
from ml.training.train import split_entity_disjoint_temporal, train_and_evaluate
from services.api.src.fraud.application.schemas import FraudScoreRequest
from services.api.src.fraud.application.service import FraudPredictionService
from services.api.src.fraud.domain.exceptions import PredictionFailedError
from services.api.src.fraud.infrastructure.model_registry import FraudModelRegistry


def test_synthetic_temporal_splits_are_customer_disjoint():
    df = generate_paysim_like_dataset(n_samples=3000, random_state=13)
    train, val, test, stats = split_entity_disjoint_temporal(df)

    assert train["customer_id"].nunique() < len(train)  # repeat customer histories
    assert set(train["customer_id"]).isdisjoint(set(val["customer_id"]))
    assert set(train["customer_id"]).isdisjoint(set(test["customer_id"]))
    assert set(val["customer_id"]).isdisjoint(set(test["customer_id"]))
    assert stats["purged_val_overlap_rows"] == 0
    assert stats["purged_test_overlap_rows"] == 0
    assert train["timestamp"].max() < val["timestamp"].min()
    assert val["timestamp"].max() < test["timestamp"].min()


def test_temporal_split_fails_when_entity_purging_leaves_no_usable_test():
    df = generate_paysim_like_dataset(n_samples=1000, random_state=14)
    # Make every customer appear in the test window as well as training.
    duplicated = df.iloc[-150:].copy()
    duplicated["customer_id"] = df.iloc[:150]["customer_id"].to_numpy()
    df.loc[df.index[-150:], "customer_id"] = duplicated["customer_id"].to_numpy()
    with pytest.raises(ValueError, match="test split is unusable"):
        split_entity_disjoint_temporal(df)


def test_multimodel_chronological_training_with_calibration_and_cost(tmp_path):
    meta = train_and_evaluate(n_samples=3000, artifact_dir=str(tmp_path / "v_m3"), random_state=42)
    assert meta["selected_algorithm"] in meta["validation_comparison"]
    assert "logistic_regression" in meta["validation_comparison"]
    assert "random_forest" in meta["validation_comparison"]
    assert "hist_gradient_boosting" in meta["validation_comparison"]

    for name, metrics in meta["validation_comparison"].items():
        assert "brier_score" in metrics
        assert "expected_calibration_error" in metrics
        assert "calibration_curve" in metrics
        assert "false_positives_per_1000" in metrics
        assert "false_positive_cost_inr" in metrics
        assert "fraud_loss_captured_ratio" in metrics
        assert "pr_auc" in metrics

    test_m = meta["held_out_test_metrics"]
    assert "single_request_latency_ms" in test_m
    assert {"p50_ms", "p95_ms", "p99_ms"}.issubset(test_m["single_request_latency_ms"].keys())
    assert meta["artifact_size_kb"] > 0
    assert meta["model_load_time_ms"] >= 0
    assert "split_stats" in meta
    assert len(meta["segmented_test_metrics"]) >= 1
    assert len(meta["feature_importance"]) == 11
    assert os.path.exists(os.path.join(str(tmp_path / "v_m3"), "model.joblib"))


@pytest.mark.asyncio
async def test_shadow_inference_and_nonzero_failure_handling(tmp_path):
    v1_dir = tmp_path / "v1"
    v2_dir = tmp_path / "v2"
    train_and_evaluate(n_samples=2000, artifact_dir=str(v1_dir), random_state=1)
    m2 = train_and_evaluate(n_samples=2000, artifact_dir=str(v2_dir), random_state=2)
    m2["model_version"] = "v2"
    (v2_dir / "metadata.json").write_text(json.dumps(m2))

    reg = FraudModelRegistry(artifact_base_dir=str(tmp_path), default_version="v1")
    shadow_cfg = reg.set_shadow_model("v2")
    assert shadow_cfg["shadow_version"] == "v2"

    svc = FraudPredictionService(registry=reg)
    req = FraudScoreRequest(
        transaction_id="txn_shadow_1",
        amount=75000.0,
        transaction_hour=2,
        transaction_frequency=8,
        avg_amount=10000.0,
        account_age_days=5,
        failed_attempts=2,
        geo_country="IN",
        device_fingerprint="fp_shadow",
        is_new_device=True,
        is_new_location=True,
    )
    res = await svc.score_transaction(req, tenant_id="tenant_shadow")
    assert res.model_version == "v1"
    assert 0.0 <= res.fraud_probability <= 1.0

    # Inference failure must raise PredictionFailedError (never silently return 0.0)
    class _BrokenModel:
        def predict_proba(self, X):
            raise RuntimeError("inference crashed")

    reg._loaded_models["v1"] = _BrokenModel()
    with pytest.raises(PredictionFailedError):
        await svc.score_transaction(req, tenant_id="tenant_shadow")
