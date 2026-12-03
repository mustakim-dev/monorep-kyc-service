import os
import uuid
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from ml.training.auto_train import (
    evaluate_promotion_gate,
    load_auto_train_history,
    run_auto_training_with_registry,
)
from ml.training.train import train_and_evaluate
from services.api.src.api.v1 import fraud as fraud_api
from services.api.src.core.auth import auth_service
from services.api.src.fraud.infrastructure.model_registry import FraudModelRegistry
from services.api.src.main import app


def test_auto_train_with_feedback_and_promotion_gate(tmp_path):
    v1_dir = tmp_path / "v1"
    train_and_evaluate(n_samples=1500, artifact_dir=str(v1_dir), random_state=42)

    reg = FraudModelRegistry(artifact_base_dir=str(tmp_path), default_version="v1")

    labeled = [
        {
            "label": "TRUE_POSITIVE",
            "timestamp": datetime.now(timezone.utc),
            "features_json": {
                "amount": 95000.0,
                "transaction_hour": 2,
                "is_new_device": True,
                "is_new_location": True,
                "account_age_days": 4,
                "failed_attempts": 3,
                "velocity": {"tx_count_1h": 9, "avg_amount_30d": 1500.0},
            },
        },
        {
            "label": "FALSE_POSITIVE",
            "timestamp": datetime.now(timezone.utc),
            "features_json": {
                "amount": 450.0,
                "transaction_hour": 14,
                "is_new_device": False,
                "is_new_location": False,
                "account_age_days": 900,
                "failed_attempts": 0,
                "velocity": {"tx_count_1h": 1, "avg_amount_30d": 500.0},
            },
        },
    ]

    summary = run_auto_training_with_registry(
        registry=reg,
        labeled_records=labeled,
        min_total_samples=1200,
        n_synthetic_samples=1200,
        auto_promote=True,
        random_state=7,
    )

    assert summary["model_version"] == "v2"
    assert summary["real_labeled_samples"] == 2
    assert summary["promotion_gate_passed"] is True
    assert summary["action_taken"] == "PROMOTED"
    assert reg.default_version == "v2"
    assert os.path.exists(os.path.join(str(tmp_path / "v2"), "model.joblib"))

    history = load_auto_train_history(str(tmp_path))
    assert len(history) == 1
    assert history[0]["model_version"] == "v2"

    # Promotion gate rejects degraded model
    ok, reason = evaluate_promotion_gate(
        new_metrics={"pr_auc": 0.75, "brier_score": 0.001},
        active_metadata={"held_out_test_metrics": {"pr_auc": 0.99, "brier_score": 0.001}},
    )
    assert ok is False
    assert "PR-AUC regression" in reason

    # Stage shadow when auto_promote=False
    shadow_summary = run_auto_training_with_registry(
        registry=reg,
        labeled_records=labeled,
        min_total_samples=1200,
        n_synthetic_samples=1200,
        auto_promote=False,
        stage_shadow_on_hold=True,
        random_state=9,
    )
    assert shadow_summary["model_version"] == "v3"
    assert shadow_summary["action_taken"] == "STAGED_SHADOW"
    assert reg.shadow_version == "v3"
    assert reg.default_version == "v2"


@pytest.mark.asyncio
async def test_auto_train_api_endpoints(tmp_path, monkeypatch):
    v1_dir = tmp_path / "v1"
    train_and_evaluate(n_samples=3000, artifact_dir=str(v1_dir), random_state=42)
    isolated_registry = FraudModelRegistry(artifact_base_dir=str(tmp_path), default_version="v1")
    monkeypatch.setattr(fraud_api, "model_registry", isolated_registry)

    tenant_id = f"tenant_autml_{uuid.uuid4().hex[:8]}"
    client_token = auth_service.create_jwt_token("ml-client-1", tenant_id, "API_CLIENT")
    admin_token = auth_service.create_jwt_token("ml-admin-1", tenant_id, "TENANT_ADMIN")
    client_headers = {
        "X-Tenant-ID": tenant_id,
        "Authorization": f"Bearer {client_token}",
    }
    headers = {
        "X-Tenant-ID": tenant_id,
        "Authorization": f"Bearer {admin_token}",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        score_res = await ac.post(
            "/api/v1/fraud/score",
            json={
                "transaction_id": f"TXN_AT_{uuid.uuid4().hex[:8]}",
                "amount": 88000.0,
                "transaction_hour": 3,
                "transaction_frequency": 9,
                "is_new_device": True,
                "is_new_location": True,
            },
            headers=client_headers,
        )
        assert score_res.status_code == 200
        assessment_id = score_res.json()["assessment_id"]

        fb_res = await ac.post(
            f"/api/v1/fraud/assessments/{assessment_id}/feedback",
            json={"analyst_label": "TRUE_POSITIVE", "notes": "Confirmed fraudulent takeover for auto-train test."},
            headers=headers,
        )
        assert fb_res.status_code == 200

        train_res = await ac.post(
            "/api/v1/fraud/model/auto-train",
            json={
                "min_total_samples": 3000,
                "n_synthetic_samples": 3000,
                "auto_promote": True,
                "random_state": 42,
            },
            headers=headers,
        )
        assert train_res.status_code == 200
        train_data = train_res.json()
        assert train_data["model_version"] == "v2"
        assert train_data["real_labeled_samples"] >= 1
        assert train_data["action_taken"] in ("PROMOTED", "STAGED_SHADOW")

        status_res = await ac.get("/api/v1/fraud/model/auto-train/status", headers=headers)
        assert status_res.status_code == 200
        status_data = status_res.json()
        assert status_data["active_version"] in ("v1", "v2")
        assert status_data["labeled_feedback_count"] >= 1
        assert len(status_data["recent_runs"]) >= 1
