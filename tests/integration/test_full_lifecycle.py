import pytest
from httpx import AsyncClient, ASGITransport
from services.api.src.main import app
from services.api.src.core.auth import auth_service

@pytest.mark.asyncio
async def test_full_kyc_lifecycle_end_to_end():
    """
    End-to-End KYC Integration Test:
    Simulates complete journey from onboarding to final approval with Separation of Duties.
    """
    tenant_id = "tenant_fintech_prod"
    submitter_token = auth_service.create_jwt_token(
        user_id="user-applicant-submitter",
        tenant_id=tenant_id,
        role="API_CLIENT"
    )
    submitter_headers = {
        "Authorization": f"Bearer {submitter_token}",
        "X-Tenant-ID": tenant_id
    }

    reviewer_token = auth_service.create_jwt_token(
        user_id="compliance-reviewer-01",
        tenant_id=tenant_id,
        role="REVIEWER"
    )
    reviewer_headers = {
        "Authorization": f"Bearer {reviewer_token}",
        "X-Tenant-ID": tenant_id
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Health check
        res_health = await ac.get("/health")
        assert res_health.status_code == 200
        assert res_health.json()["status"] == "healthy"

        # 2. Create Application as submitter
        app_payload = {
            "customer_type": "INDIVIDUAL",
            "full_name": "RAHUL KUMAR SHARMA",
            "dob": "1990-08-15",
            "tax_id": "ABCDE1234F",
            "policy_version": "v1.0"
        }
        res_app = await ac.post("/api/v1/applications", json=app_payload, headers=submitter_headers)
        assert res_app.status_code == 201
        app_data = res_app.json()
        app_id = app_data["id"]
        assert app_data["status"] == "DRAFT"
        assert app_data["version"] == 1

        # 3. Request Presigned Upload URL
        upload_payload = {"filename": "pan.jpg", "document_type": "PAN"}
        res_upload = await ac.post(
            f"/api/v1/applications/{app_id}/documents/presigned-upload",
            json=upload_payload,
            headers=submitter_headers
        )
        assert res_upload.status_code == 201
        doc_id = res_upload.json()["document_id"]
        assert "upload_url" in res_upload.json()

        # 4. Confirm Upload with SHA-256 Hash
        confirm_payload = {
            "file_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "file_size_bytes": 102400,
            "mime_type": "image/jpeg"
        }
        res_confirm = await ac.post(
            f"/api/v1/applications/{app_id}/documents/{doc_id}/confirm",
            json=confirm_payload,
            headers=submitter_headers
        )
        assert res_confirm.status_code == 200
        assert res_confirm.json()["ocr_status"] == "pending_dispatch"

        # 5. Submit Application (DRAFT -> SUBMITTED)
        res_submit = await ac.post(
            f"/api/v1/applications/{app_id}/submit",
            json={"version": 1},
            headers=submitter_headers
        )
        assert res_submit.status_code == 200
        assert res_submit.json()["status"] == "SUBMITTED"
        assert res_submit.json()["version"] == 2

        # 6. Trigger External Verification (PAN NSDL Sandbox)
        res_verif = await ac.post(
            f"/api/v1/applications/{app_id}/verifications",
            json={"document_type": "PAN"},
            headers=reviewer_headers
        )
        assert res_verif.status_code == 201
        assert res_verif.json()["status"] == "SUCCESS"

        # 7. Assess Risk Profile
        res_risk = await ac.post(
            f"/api/v1/applications/{app_id}/risk-assessment",
            headers=reviewer_headers
        )
        assert res_risk.status_code == 200
        risk_data = res_risk.json()
        assert risk_data["total_risk_score"] < 60
        assert risk_data["risk_tier"] in ["LOW", "MEDIUM"]

        # 8. Acquire Exclusive Reviewer Lock as compliance reviewer
        res_lock = await ac.post(f"/api/v1/applications/{app_id}/lock", headers=reviewer_headers)
        assert res_lock.status_code == 200
        assert res_lock.json()["is_locked"] is True

        # 9. Submit Final Decision by distinct Reviewer (Separation of Duties respected)
        decision_payload = {
            "decision": "APPROVE",
            "reason": "All checks verified clean in sandbox and matches government records.",
            "reviewer_id": "compliance-reviewer-01",
            "version": 2
        }
        res_decision = await ac.post(
            f"/api/v1/applications/{app_id}/decisions",
            json=decision_payload,
            headers=reviewer_headers
        )
        assert res_decision.status_code == 200
        assert res_decision.json()["new_status"] == "APPROVED"
        assert res_decision.json()["version"] == 3

        # 10. Purpose-Audited Decrypted PII View
        res_pii = await ac.get(
            f"/api/v1/applications/{app_id}/pii?purpose=REGULATORY_COMPLIANCE_AUDIT",
            headers=reviewer_headers
        )
        assert res_pii.status_code == 200
        assert res_pii.json()["full_name"] == "RAHUL KUMAR SHARMA"
        assert res_pii.json()["tax_id"] == "ABCDE1234F"
        assert res_pii.json()["audit_logged"] is True
