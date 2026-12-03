import pytest
from httpx import AsyncClient, ASGITransport
from services.api.src.main import app
from services.api.src.core.auth import auth_service


@pytest.mark.asyncio
async def test_fraud_score_high_risk_transaction_and_persistence():
    token = auth_service.create_jwt_token("user-fraud-01", "tenant_fintech_alpha", "API_CLIENT")
    headers = {
        "X-Tenant-ID": "tenant_fintech_alpha",
        "Authorization": f"Bearer {token}",
    }
    payload = {
        "transaction_id": "TXN1001",
        "amount": 85000,
        "avg_amount": 1500,
        "account_age_days": 4,
        "failed_attempts": 3,
        "transaction_hour": 2,
        "transaction_frequency": 8,
        "is_new_device": True,
        "is_new_location": True,
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.post("/fraud/score", json=payload, headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["transaction_id"] == "TXN1001"
        assert 0.70 <= data["fraud_score"] <= 1.0
        assert data["risk_level"] == "HIGH"
        assert data["model_version"] == "v1"
        assert len(data["risk_factors"]) >= 1

        # Verify persisted assessment history via API
        hist_res = await ac.get("/fraud/assessments/TXN1001", headers=headers)
        assert hist_res.status_code == 200
        history = hist_res.json()
        assert len(history) >= 1
        assert history[0]["transaction_id"] == "TXN1001"
        assert history[0]["risk_level"] == "HIGH"


@pytest.mark.asyncio
async def test_fraud_score_low_risk_transaction_v1_route():
    token = auth_service.create_jwt_token("user-fraud-02", "tenant_fintech_alpha", "API_CLIENT")
    headers = {
        "X-Tenant-ID": "tenant_fintech_alpha",
        "Authorization": f"Bearer {token}",
    }
    payload = {
        "transaction_id": "TXN_LOW_001",
        "amount": 350.0,
        "transaction_hour": 14,
        "transaction_frequency": 1,
        "is_new_device": False,
        "is_new_location": False,
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.post("/api/v1/fraud/score", json=payload, headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["transaction_id"] == "TXN_LOW_001"
        assert 0.0 <= data["fraud_score"] < 0.30
        assert data["risk_level"] == "LOW"
        assert data["model_version"] == "v1"


@pytest.mark.asyncio
async def test_fraud_score_validation_and_auth_errors():
    token = auth_service.create_jwt_token("user-fraud-03", "tenant_fintech_alpha", "API_CLIENT")
    headers = {
        "X-Tenant-ID": "tenant_fintech_alpha",
        "Authorization": f"Bearer {token}",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Invalid negative amount -> 422
        res_neg = await ac.post("/fraud/score", json={
            "transaction_id": "TXN_BAD",
            "amount": -100,
            "transaction_hour": 10,
            "transaction_frequency": 1,
            "is_new_device": False,
            "is_new_location": False,
        }, headers=headers)
        assert res_neg.status_code == 422

        # 2. Missing tenant header -> 400
        res_no_tenant = await ac.post("/fraud/score", json={
            "transaction_id": "TXN_NO_TENANT",
            "amount": 100,
            "transaction_hour": 10,
            "transaction_frequency": 1,
            "is_new_device": False,
            "is_new_location": False,
        })
        assert res_no_tenant.status_code == 400


@pytest.mark.asyncio
async def test_fraud_score_exception_handling_503_and_500():
    from unittest.mock import AsyncMock, MagicMock
    from services.api.src.api.v1.fraud import get_fraud_service
    from services.api.src.fraud.domain.exceptions import (
        ModelNotLoadedError,
        FraudPersistenceError,
        PredictionFailedError,
    )

    token = auth_service.create_jwt_token("user-fraud-err", "tenant_fintech_alpha", "API_CLIENT")
    headers = {
        "X-Tenant-ID": "tenant_fintech_alpha",
        "Authorization": f"Bearer {token}",
    }
    valid_payload = {
        "transaction_id": "TXN_ERR_TEST",
        "amount": 5000,
        "transaction_hour": 12,
        "transaction_frequency": 2,
        "is_new_device": False,
        "is_new_location": False,
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        try:
            # 1. Missing Model -> 503 without leaking paths
            mock_svc_missing = MagicMock()
            mock_svc_missing.score_transaction = AsyncMock(side_effect=ModelNotLoadedError("/secret/path/v1"))
            app.dependency_overrides[get_fraud_service] = lambda: mock_svc_missing
            res_503 = await ac.post("/fraud/score", json=valid_payload, headers=headers)
            assert res_503.status_code == 503
            assert "/secret/path" not in res_503.text

            # 2. Database Failure -> 503 without leaking SQL
            mock_svc_db = MagicMock()
            mock_svc_db.score_transaction = AsyncMock(side_effect=FraudPersistenceError("SELECT * FROM secret_table"))
            app.dependency_overrides[get_fraud_service] = lambda: mock_svc_db
            res_db = await ac.post("/fraud/score", json=valid_payload, headers=headers)
            assert res_db.status_code == 503
            assert "secret_table" not in res_db.text

            # 3. Prediction Failure -> 500 without leaking traceback
            mock_svc_pred = MagicMock()
            mock_svc_pred.score_transaction = AsyncMock(side_effect=PredictionFailedError("numpy crash"))
            app.dependency_overrides[get_fraud_service] = lambda: mock_svc_pred
            res_500 = await ac.post("/fraud/score", json=valid_payload, headers=headers)
            assert res_500.status_code == 500
            assert "numpy crash" not in res_500.text
        finally:
            app.dependency_overrides.pop(get_fraud_service, None)
