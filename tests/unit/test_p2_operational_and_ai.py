import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select

from services.api.src.main import app
from services.api.src.config import settings
from services.api.src.core.auth import auth_service
from services.api.src.models.entities import Application, Document, Verification
from services.workers.src import ocr_worker, verification_worker
from tests.conftest import TestSessionLocal


@pytest.mark.asyncio
async def test_ocr_worker_marks_failed_when_bytes_missing(monkeypatch):
    monkeypatch.setattr(ocr_worker, "AsyncSessionLocal", TestSessionLocal)

    async with TestSessionLocal() as session:
        app_row = Application(id="app-ocr-w1", tenant_id="tenant_w")
        doc_row = Document(
            id="doc-ocr-w1",
            tenant_id="tenant_w",
            application_id="app-ocr-w1",
            document_type="PAN",
            file_sha256="0" * 64,
            storage_path="tenants/tenant_w/applications/app-ocr-w1/doc-ocr-w1/missing.jpg",
            file_size_bytes=123,
            mime_type="image/jpeg",
            ocr_status="pending_dispatch",
        )
        session.add_all([app_row, doc_row])
        await session.commit()

    await ocr_worker.handle_ocr_job(
        {"document_id": "doc-ocr-w1", "tenant_id": "tenant_w", "document_type": "PAN"}
    )

    async with TestSessionLocal() as session:
        res = await session.execute(select(Document).where(Document.id == "doc-ocr-w1"))
        updated = res.scalar_one()
        assert updated.ocr_status == "failed"


@pytest.mark.asyncio
async def test_verification_worker_persists_verification_record(monkeypatch):
    monkeypatch.setattr(verification_worker, "AsyncSessionLocal", TestSessionLocal)

    async with TestSessionLocal() as session:
        session.add(Application(id="app-ver-w1", tenant_id="tenant_w"))
        await session.commit()

    await verification_worker.handle_verification_job(
        {
            "application_id": "app-ver-w1",
            "tenant_id": "tenant_w",
            "document_type": "PAN",
            "identity_data": {"tax_id": "ABCDE1234F", "full_name": "TEST CITIZEN"},
        }
    )

    async with TestSessionLocal() as session:
        res = await session.execute(select(Verification).where(Verification.application_id == "app-ver-w1"))
        ver = res.scalar_one()
        assert ver.provider_id == "CASHFREE_PAN_SYNC"
        assert ver.status == "SUCCESS"


@pytest.mark.asyncio
async def test_fraud_feedback_and_drift_metrics_endpoints():
    token = auth_service.create_jwt_token("reviewer-1", "tenant_fraud_p2", "TENANT_ADMIN")
    headers = {"Authorization": f"Bearer {token}", "X-Tenant-ID": "tenant_fraud_p2"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        score_res = await ac.post(
            "/api/v1/fraud/score",
            json={
                "transaction_id": "txn-p2-001",
                "amount": 95000.0,
                "transaction_hour": 2,
                "transaction_frequency": 9,
                "is_new_device": True,
                "is_new_location": True,
                "amount_to_avg_ratio": 8.0,
                "account_age_days": 5,
                "failed_attempts": 3,
            },
            headers=headers,
        )
        assert score_res.status_code == 200
        assessment_id = score_res.json()["assessment_id"]

        fb_res = await ac.post(
            f"/api/v1/fraud/assessments/{assessment_id}/feedback",
            json={"analyst_label": "TRUE_POSITIVE", "notes": "Confirmed account takeover velocity."},
            headers=headers,
        )
        assert fb_res.status_code == 200
        assert fb_res.json()["analyst_label"] == "TRUE_POSITIVE"

        drift_res = await ac.get("/api/v1/fraud/metrics/drift", headers=headers)
        assert drift_res.status_code == 200
        drift_data = drift_res.json()
        assert drift_data["total_assessments"] >= 1
        assert drift_data["feedback_counts"]["TRUE_POSITIVE"] >= 1


@pytest.mark.asyncio
async def test_aml_live_mode_fails_closed_and_str_export_rbac(monkeypatch):
    admin_token = auth_service.create_jwt_token("admin-1", "tenant_aml_p2", "TENANT_ADMIN")
    client_token = auth_service.create_jwt_token("client-1", "tenant_aml_p2", "API_CLIENT")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        create_res = await ac.post(
            "/api/v1/applications",
            json={"full_name": "PEP_MINISTER TEST", "dob": "1980-01-01", "tax_id": "ABCDE1234F"},
            headers={"Authorization": f"Bearer {admin_token}", "X-Tenant-ID": "tenant_aml_p2"},
        )
        assert create_res.status_code == 201
        app_id = create_res.json()["id"]

        # API_CLIENT cannot export STR (anti-tipping-off)
        forbidden_res = await ac.get(
            f"/api/v1/kyc/{app_id}/screening/export-str",
            headers={"Authorization": f"Bearer {client_token}", "X-Tenant-ID": "tenant_aml_p2"},
        )
        assert forbidden_res.status_code == 403

        # TENANT_ADMIN can export STR
        ok_res = await ac.get(
            f"/api/v1/kyc/{app_id}/screening/export-str",
            headers={"Authorization": f"Bearer {admin_token}", "X-Tenant-ID": "tenant_aml_p2"},
        )
        assert ok_res.status_code == 200
        assert ok_res.json()["report_format"] == "FIU-IND-STR-SUMMARY-V1"

        # Live AML without key fails closed with 503
        monkeypatch.setattr(settings, "AML_PROVIDER_MODE", "live")
        monkeypatch.setattr(settings, "AML_PROVIDER_API_KEY", None)
        live_res = await ac.post(
            f"/api/v1/kyc/{app_id}/screening",
            json={},
            headers={"Authorization": f"Bearer {admin_token}", "X-Tenant-ID": "tenant_aml_p2"},
        )
        assert live_res.status_code == 503
