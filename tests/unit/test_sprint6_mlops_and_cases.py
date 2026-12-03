import shutil
import pytest
from httpx import AsyncClient, ASGITransport

from services.api.src.main import app
from services.api.src.core.auth import auth_service
from services.api.src.fraud.infrastructure.model_registry import FraudModelRegistry
from ml.training.retrain_and_promote import retrain_and_evaluate_challenger


@pytest.mark.asyncio
async def test_fraud_score_includes_sprint3_contract_and_case_workflow():
    token = auth_service.create_jwt_token("officer-1", "tenant_sprint5", "TENANT_ADMIN")
    headers = {"Authorization": f"Bearer {token}", "X-Tenant-ID": "tenant_sprint5"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.post(
            "/fraud/score",
            json={
                "transaction_id": "txn-sprint3-001",
                "amount": 95000.0,
                "transaction_hour": 2,
                "transaction_frequency": 9,
                "is_new_device": True,
                "is_new_location": True,
                "avg_transaction_amount": 10000.0,
                "account_age_days": 4,
                "failed_attempts": 3,
            },
            headers=headers,
        )
        assert res.status_code == 200
        body = res.json()
        assert body["fraud_probability"] == body["fraud_score"]
        assert 0 <= body["risk_score"] <= 100
        assert body["prediction"] == "FRAUDULENT"
        alert_id = body["compliance_alert_id"]
        assert alert_id is not None

        # Assign and transition case through UNDER_INVESTIGATION -> FALSE_POSITIVE
        assign_res = await ac.post(
            f"/api/v1/fraud/alerts/{alert_id}/assign",
            json={"officer_id": "compliance-officer-7"},
            headers=headers,
        )
        assert assign_res.status_code == 200
        assert assign_res.json()["assigned_to"] == "compliance-officer-7"
        assert assign_res.json()["status"] == "UNDER_INVESTIGATION"

        fp_res = await ac.post(
            f"/api/v1/fraud/alerts/{alert_id}/transition",
            json={"status": "FALSE_POSITIVE", "notes": "Customer confirmed travel via phone."},
            headers=headers,
        )
        assert fp_res.status_code == 200
        assert fp_res.json()["status"] == "FALSE_POSITIVE"


def test_model_registry_controlled_promotion_and_rollback(tmp_path):
    base_dir = tmp_path / "artifacts"
    shutil.copytree("ml/artifacts/v1", base_dir / "v1")
    shutil.copytree("ml/artifacts/v1", base_dir / "v2")

    reg = FraudModelRegistry(artifact_base_dir=str(base_dir), default_version="v1")
    assert reg.default_version == "v1"

    promo = reg.promote_model("v2")
    assert promo["active_version"] == "v2"
    assert promo["previous_version"] == "v1"
    assert reg.default_version == "v2"

    # Pointer persists across new registry instance
    reg2 = FraudModelRegistry(artifact_base_dir=str(base_dir), default_version="v1")
    assert reg2.default_version == "v2"

    rb = reg2.rollback_model()
    assert rb["active_version"] == "v1"
    assert reg2.default_version == "v1"


def test_retrain_and_promote_gate(tmp_path):
    from ml.training.train import train_and_evaluate

    base_dir = tmp_path / "retrain_artifacts"
    train_and_evaluate(n_samples=3000, artifact_dir=str(base_dir / "v1"), random_state=42)

    # 1. Passing gate promotes v2
    ok = retrain_and_evaluate_challenger(
        artifact_base_dir=str(base_dir),
        challenger_version="v2",
        min_pr_auc=0.70,
        max_fpr=0.10,
        n_samples=3000,
    )
    assert ok["passed_gate"] is True
    assert ok["promoted"] is True

    # 2. Unreachable gate blocks promotion of v3
    blocked = retrain_and_evaluate_challenger(
        artifact_base_dir=str(base_dir),
        challenger_version="v3",
        min_pr_auc=1.01,
        max_fpr=0.0,
        n_samples=2000,
    )
    assert blocked["passed_gate"] is False
    assert blocked["promoted"] is False
