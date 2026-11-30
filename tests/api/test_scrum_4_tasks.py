import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select

from services.api.src.main import app
from services.api.src.core.auth import auth_service
from services.api.src.models.entities import OutboxMessage
from tests.conftest import TestSessionLocal


@pytest.mark.asyncio
async def test_console_contains_all_four_scrum_tabs():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.get("/console")
        assert res.status_code == 200
        html = res.text
        assert "1. AI-Assisted KYC" in html
        assert "2. ML Fraud Scoring" in html
        assert "3. Configurable Rule Engine" in html
        assert "4. Compliance Alerts" in html


@pytest.mark.asyncio
async def test_scrum_task1_kyc_tracking_and_task2_model_info():
    token = auth_service.create_jwt_token("user-scrum", "tenant_scrum", "TENANT_ADMIN")
    headers = {"Authorization": f"Bearer {token}", "X-Tenant-ID": "tenant_scrum"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        create_res = await ac.post(
            "/api/v1/applications",
            json={"full_name": "Scrum User", "dob": "1992-02-02", "tax_id": "ABCDE1234F"},
            headers=headers,
        )
        assert create_res.status_code == 201
        app_id = create_res.json()["id"]

        track_res = await ac.get(f"/api/v1/applications/{app_id}/tracking", headers=headers)
        assert track_res.status_code == 200
        steps = track_res.json()["steps"]
        assert steps["application_created"] is True
        assert steps["document_uploaded"] is False

        model_res = await ac.get("/api/v1/fraud/model/info", headers=headers)
        assert model_res.status_code == 200
        assert model_res.json()["model_version"] == "v1"
        assert model_res.json()["approved_for_serving"] is True


@pytest.mark.asyncio
async def test_scrum_task3_configurable_rules_and_task4_compliance_auto_flag():
    token = auth_service.create_jwt_token("reviewer-scrum", "tenant_scrum_rules", "TENANT_ADMIN")
    headers = {"Authorization": f"Bearer {token}", "X-Tenant-ID": "tenant_scrum_rules"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. List default seeded rules
        rules_res = await ac.get("/api/v1/fraud/rules", headers=headers)
        assert rules_res.status_code == 200
        rules = rules_res.json()
        assert len(rules) == 3

        # 2. Create custom device fingerprint blocklist rule
        create_rule = await ac.post(
            "/api/v1/fraud/rules",
            json={
                "rule_code": "DEV_BLOCKLIST_TEST",
                "name": "Blocklisted Device Fingerprint",
                "rule_type": "DEVICE_FINGERPRINT",
                "threshold_config": {"blocked_fingerprints": ["fp_bad_device_99"]},
                "risk_points": 70,
                "is_active": True,
            },
            headers=headers,
        )
        assert create_rule.status_code == 201
        rule_id = create_rule.json()["id"]

        # 3. Score transaction hitting blocklisted device + velocity -> auto-flags compliance alert
        score_res = await ac.post(
            "/fraud/score",
            json={
                "transaction_id": "txn-scrum-high-001",
                "amount": 95000.0,
                "transaction_hour": 2,
                "transaction_frequency": 9,
                "is_new_device": True,
                "is_new_location": True,
                "avg_transaction_amount": 10000.0,
                "account_age_days": 3,
                "failed_attempts": 4,
                "device_fingerprint": "fp_bad_device_99",
                "geo_country": "IN",
            },
            headers=headers,
        )
        assert score_res.status_code == 200
        sdata = score_res.json()
        assert sdata["risk_level"] == "HIGH"
        assert any("DEV_BLOCKLIST_TEST" in r for r in sdata["triggered_rules"])
        assert sdata["compliance_notified"] is True
        assert sdata["compliance_alert_id"] is not None

        # 4. Verify outbox notification event persisted
        async with TestSessionLocal() as session:
            ob_res = await session.execute(
                select(OutboxMessage).where(
                    OutboxMessage.tenant_id == "tenant_scrum_rules",
                    OutboxMessage.topic == "fraud.high_risk.flagged",
                )
            )
            assert ob_res.scalar_one_or_none() is not None

        # 5. List, acknowledge, and resolve compliance alert
        alerts_res = await ac.get("/api/v1/fraud/alerts", headers=headers)
        assert alerts_res.status_code == 200
        alerts = alerts_res.json()
        assert len(alerts) >= 1
        alert_id = alerts[0]["id"]
        assert alerts[0]["notification_status"] == "SENT"

        ack_res = await ac.post(f"/api/v1/fraud/alerts/{alert_id}/acknowledge", headers=headers)
        assert ack_res.status_code == 200
        assert ack_res.json()["status"] == "ACKNOWLEDGED"

        res_res = await ac.post(
            f"/api/v1/fraud/alerts/{alert_id}/resolve",
            json={"resolution_notes": "Account frozen and STR filed with compliance."},
            headers=headers,
        )
        assert res_res.status_code == 200
        assert res_res.json()["status"] == "RESOLVED"

        # 6. Toggle rule OFF via PATCH
        patch_res = await ac.patch(
            f"/api/v1/fraud/rules/{rule_id}",
            json={"is_active": False},
            headers=headers,
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["is_active"] is False
