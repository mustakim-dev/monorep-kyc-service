import io
import pytest
from httpx import AsyncClient, ASGITransport
from PIL import Image, ImageDraw

from services.api.src.main import app
from services.api.src.core.auth import auth_service


@pytest.mark.asyncio
async def test_pending_to_completed_and_audit_hash_chain():
    token = auth_service.create_jwt_token("maker-track-1", "tenant_fintech_alpha", "API_CLIENT")
    headers = {
        "X-Tenant-ID": "tenant_fintech_alpha",
        "Authorization": f"Bearer {token}",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Create unfinished application -> saved as DRAFT (pending) with AES-256-GCM & audit hash
        create_res = await ac.post(
            "/api/v1/applications",
            json={
                "customer_type": "INDIVIDUAL",
                "full_name": "RAHUL KUMAR SHARMA",
                "dob": "1990-08-15",
                "tax_id": "ABCDE1234F",
            },
            headers=headers,
        )
        assert create_res.status_code == 201
        app_id = create_res.json()["id"]
        assert create_res.json()["status"] == "DRAFT"

        # 2. Finalize while unfinished -> stays PENDING and reports next_pending_step
        fin_pending = await ac.post(f"/api/v1/applications/{app_id}/finalize", headers=headers)
        assert fin_pending.status_code == 200
        assert fin_pending.json()["overall_state"] == "PENDING"
        assert fin_pending.json()["status"] == "DRAFT"
        assert fin_pending.json()["next_pending_step"] == "document_uploaded"

        # 3. Upload valid PAN image
        img = Image.new("RGB", (856, 540), color=(255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.text((40, 40), "INCOME TAX DEPARTMENT\nABCDE1234F\nRAHUL KUMAR SHARMA\n15/08/1990", fill=(0, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        up_res = await ac.post(
            f"/api/v1/applications/{app_id}/documents/upload",
            files={"file": ("pan.png", buf.getvalue(), "image/png")},
            data={"document_type": "PAN"},
            headers=headers,
        )
        assert up_res.status_code == 201

        # 4. Trigger provider verification & risk assessment
        ver_res = await ac.post(
            f"/api/v1/applications/{app_id}/verifications",
            json={"document_type": "PAN"},
            headers=headers,
        )
        assert ver_res.status_code == 201

        risk_res = await ac.post(f"/api/v1/applications/{app_id}/risk-assessment", headers=headers)
        assert risk_res.status_code == 200

        # 5. Finalize now that all steps pass -> APPROVED / COMPLETED
        fin_done = await ac.post(f"/api/v1/applications/{app_id}/finalize", headers=headers)
        assert fin_done.status_code == 200
        assert fin_done.json()["overall_state"] == "COMPLETED"
        assert fin_done.json()["status"] == "APPROVED"
        assert fin_done.json()["failed_step"] is None

        # 6. Audit trail has HMAC-SHA256 hash chain and AES-256-GCM metadata
        audit_res = await ac.get(f"/api/v1/applications/{app_id}/audit-trail", headers=headers)
        assert audit_res.status_code == 200
        audit_data = audit_res.json()
        assert audit_data["encryption_metadata"]["algorithm"] == "AES-256-GCM"
        assert audit_data["encryption_metadata"]["hash_chain_algorithm"] == "HMAC-SHA256"
        assert audit_data["total_events"] >= 4
        assert all(ev["event_hash"] and ev["prev_hash"] for ev in audit_data["events"])


@pytest.mark.asyncio
async def test_failed_tamper_step_reports_reason_and_rejects():
    token = auth_service.create_jwt_token("maker-track-2", "tenant_fintech_alpha", "API_CLIENT")
    headers = {
        "X-Tenant-ID": "tenant_fintech_alpha",
        "Authorization": f"Bearer {token}",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        create_res = await ac.post(
            "/api/v1/applications",
            json={
                "customer_type": "INDIVIDUAL",
                "full_name": "TAMPER TEST",
                "dob": "1991-01-01",
                "tax_id": "ABCDE1234F",
            },
            headers=headers,
        )
        app_id = create_res.json()["id"]

        # Upload image containing Photoshop signature to trigger forensics failure
        img = Image.new("RGB", (856, 540), color=(255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        tampered_bytes = buf.getvalue() + b"Adobe Photoshop CC 2024"

        up_res = await ac.post(
            f"/api/v1/applications/{app_id}/documents/upload",
            files={"file": ("pan_edited.png", tampered_bytes, "image/png")},
            data={"document_type": "PAN"},
            headers=headers,
        )
        assert up_res.status_code == 201

        track_res = await ac.get(f"/api/v1/applications/{app_id}/tracking", headers=headers)
        assert track_res.status_code == 200
        assert track_res.json()["failed_step"] == "document_forensics"
        assert track_res.json()["failed_document_type"] == "PAN"
        assert track_res.json()["failed_document_id"] is not None
        assert track_res.json()["redirect_step"] == "document_forensics"
        assert "Photoshop" in track_res.json()["failure_reason"]

        pdf_res = await ac.get(f"/api/v1/applications/{app_id}/report.pdf", headers=headers)
        assert pdf_res.status_code == 200
        assert pdf_res.headers["content-type"] == "application/pdf"
        assert pdf_res.content.startswith(b"%PDF-")

        fin_res = await ac.post(f"/api/v1/applications/{app_id}/finalize", headers=headers)
        assert fin_res.status_code == 200
        assert fin_res.json()["overall_state"] == "REJECTED"
        assert fin_res.json()["status"] == "REJECTED"
        assert fin_res.json()["failed_step"] == "document_forensics"


@pytest.mark.asyncio
async def test_console_serves_step_diagnostics_and_audit_controls():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.get("/console")
        assert res.status_code == 200
        assert "finalizeKyc()" in res.text
        assert "fetchTracking()" in res.text
        assert "fetchAuditTrail()" in res.text
        assert "viewCasePdf()" in res.text

        for doc_path in ("/docs", "/redoc", "/openapi.json", "/db-docs"):
            doc_res = await ac.get(doc_path)
            assert doc_res.status_code == 200

        openapi_paths = (await ac.get("/openapi.json")).json()["paths"]
        assert "/api/v1/applications/{application_id}/finalize" in openapi_paths
        assert "/api/v1/applications/{application_id}/audit-trail" in openapi_paths
        assert "/api/v1/applications/{application_id}/tracking" in openapi_paths
        assert "/api/v1/applications/{application_id}/report.pdf" in openapi_paths


@pytest.mark.asyncio
async def test_rate_limiting_and_webhook_ssrf_guard():
    decider_tok = auth_service.create_jwt_token("decider-ssrf-1", "tenant_ssrf", "REVIEWER")
    headers = {
        "X-Tenant-ID": "tenant_ssrf",
        "Authorization": f"Bearer {decider_tok}",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. SSRF URLs must be rejected with 422
        for bad_url in (
            "http://127.0.0.1:8000/hook",
            "http://169.254.169.254/latest/meta-data/",
            "http://localhost:9000/hook",
        ):
            r_bad = await ac.post(
                "/api/v1/fraud/webhooks",
                json={"url": bad_url, "event_types": ["ALERT_CREATED"], "signing_secret": "s3cr3t_key_123456"},
                headers=headers,
            )
            assert r_bad.status_code == 422

        # 2. Rate limiter returns 429 when limit exceeded
        rl_tok = auth_service.create_jwt_token("rl-user-1", "tenant_rl_test", "REVIEWER")
        rl_headers = {"X-Tenant-ID": "tenant_rl_test", "Authorization": f"Bearer {rl_tok}", "X-Test-Rate-Limit": "1"}
        r1 = await ac.get("/api/v1/fraud/webhooks", headers=rl_headers)
        assert r1.status_code == 200
        r2 = await ac.get("/api/v1/fraud/webhooks", headers=rl_headers)
        assert r2.status_code == 429
        assert r2.headers.get("Retry-After") == "60"
