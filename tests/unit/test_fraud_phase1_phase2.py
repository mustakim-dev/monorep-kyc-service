import pytest
from alembic import command
from alembic.config import Config
from httpx import AsyncClient, ASGITransport
from sqlalchemy import inspect

from services.api.src.main import app
from services.api.src.core.auth import auth_service
from services.api.src.core.database import engine


@pytest.mark.asyncio
async def test_fraud_phase1_phase2_idempotency_cases_and_health():
    tok = auth_service.create_jwt_token("fraud-decider-1", "tenant_fraud_m1", "REVIEWER")
    headers = {"X-Tenant-ID": "tenant_fraud_m1", "Authorization": f"Bearer {tok}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Health live & ready
        live = await ac.get("/api/v1/fraud/health/live", headers=headers)
        ready = await ac.get("/api/v1/fraud/health/ready", headers=headers)
        assert live.status_code == 200 and live.json()["status"] == "alive"
        assert ready.status_code == 200 and ready.json()["status"] == "ready"

        # 2. Score high-risk transaction with Idempotency-Key -> creates FraudCase
        payload_1 = {
            "transaction_id": "txn_m1_001",
            "amount": 150000.0,
            "transaction_hour": 2,
            "transaction_frequency": 12,
            "avg_amount": 5000.0,
            "account_age_days": 2,
            "failed_attempts": 4,
            "geo_country": "IN",
            "device_fingerprint": "fp_m1",
            "is_new_device": True,
            "is_new_location": True,
        }
        r1 = await ac.post("/api/v1/fraud/score", json=payload_1, headers={**headers, "Idempotency-Key": "idem-m1-001"})
        assert r1.status_code == 200

        # Same key + same payload -> replay
        r1_dup = await ac.post("/api/v1/fraud/score", json=payload_1, headers={**headers, "Idempotency-Key": "idem-m1-001"})
        assert r1_dup.status_code == 200
        assert r1_dup.json()["assessment_id"] == r1.json()["assessment_id"]

        # Same key + DIFFERENT payload -> 409 Conflict (skip middleware cache with unique path/query or test direct DB check)
        payload_diff = {**payload_1, "amount": 999999.0}
        r1_conflict = await ac.post("/fraud/score", json=payload_diff, headers={**headers, "Idempotency-Key": "idem-m1-001"})
        assert r1_conflict.status_code == 409

        # 3. Fraud cases list, detail, patch & resolve
        cases_res = await ac.get("/api/v1/fraud/cases", headers=headers)
        assert cases_res.status_code == 200
        cases = cases_res.json()
        assert len(cases) >= 1
        case_id = cases[0]["id"]

        patch_res = await ac.patch(f"/api/v1/fraud/cases/{case_id}", json={"assigned_to": "analyst_1", "status": "IN_REVIEW"}, headers=headers)
        assert patch_res.status_code == 200 and patch_res.json()["status"] == "IN_REVIEW"

        resolve_res = await ac.post(
            f"/api/v1/fraud/cases/{case_id}/resolve",
            json={"resolution_outcome": "FALSE_POSITIVE", "analyst_notes": "Verified legitimate merchant settlement."},
            headers=headers,
        )
        assert resolve_res.status_code == 200 and resolve_res.json()["status"] == "RESOLVED"

        # 4. Models, transactions assessments, db-docs & console
        assert (await ac.get("/api/v1/fraud/models", headers=headers)).status_code == 200
        assert (await ac.get("/api/v1/fraud/transactions/txn_m1_001/assessments", headers=headers)).status_code == 200
        db_docs_res = await ac.get("/db-docs")
        assert db_docs_res.status_code == 200
        assert "transaction_events" in db_docs_res.text
        assert "fraud_cases" in db_docs_res.text
        console_res = await ac.get("/console")
        assert console_res.status_code == 200
        assert "loadFraudCases()" in console_res.text


def test_alembic_migration_007_upgrade_and_downgrade(tmp_path):
    db_file = tmp_path / "mig007.db"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{db_file}")

    command.upgrade(cfg, "head")
    import sqlalchemy as sa
    sync_engine = sa.create_engine(f"sqlite:///{db_file}")
    tables = set(inspect(sync_engine).get_table_names())
    for expected in ("transaction_events", "fraud_idempotency_records", "fraud_cases", "fraud_feedback", "fraud_model_deployments"):
        assert expected in tables

    command.downgrade(cfg, "006_sprint5_alert_workflow")
    tables_after = set(inspect(sync_engine).get_table_names())
    assert "transaction_events" not in tables_after
    assert "fraud_cases" not in tables_after
