import pytest
from httpx import AsyncClient, ASGITransport

from services.api.src.main import app
from services.api.src.core.auth import auth_service
from services.api.src.api.v1.applications import normalize_application_outcome
from services.api.src.models.entities import ApplicationStatus


def test_normalized_outcome_mapping():
    assert normalize_application_outcome(ApplicationStatus.APPROVED) == "APPROVED"
    assert normalize_application_outcome(ApplicationStatus.REJECTED) == "REJECTED"
    assert normalize_application_outcome(ApplicationStatus.REQUIRES_INFO) == "NEEDS_CORRECTION"
    assert normalize_application_outcome(ApplicationStatus.DRAFT) == "PENDING_REVIEW"
    assert normalize_application_outcome(ApplicationStatus.SUBMITTED) == "PENDING_REVIEW"
    assert normalize_application_outcome(ApplicationStatus.IN_REVIEW) == "PENDING_REVIEW"
    assert normalize_application_outcome(ApplicationStatus.PENDING_SECOND_APPROVAL) == "PENDING_REVIEW"
    assert normalize_application_outcome(ApplicationStatus.ESCALATED) == "PENDING_REVIEW"


@pytest.mark.asyncio
async def test_e2e_correction_resubmission_and_normalized_outcome_flows():
    maker_token = auth_service.create_jwt_token("maker-ret-1", "tenant_ret_flow", "API_CLIENT")
    reviewer_token = auth_service.create_jwt_token("rev-ret-1", "tenant_ret_flow", "REVIEWER")
    other_tenant_token = auth_service.create_jwt_token("maker-other", "tenant_other", "API_CLIENT")

    maker_headers = {"Authorization": f"Bearer {maker_token}", "X-Tenant-ID": "tenant_ret_flow"}
    reviewer_headers = {"Authorization": f"Bearer {reviewer_token}", "X-Tenant-ID": "tenant_ret_flow"}
    other_headers = {"Authorization": f"Bearer {other_tenant_token}", "X-Tenant-ID": "tenant_other"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Registration (DRAFT)
        create_res = await ac.post(
            "/api/v1/applications",
            json={
                "full_name": "Retailer Wrong Name",
                "dob": "1990-01-01",
                "tax_id": "ABCDE1234F",
                "phone_number": "+91 98765 00001",
                "email": "retailer@example.com",
            },
            headers=maker_headers,
        )
        assert create_res.status_code == 201
        app_id = create_res.json()["id"]
        ver = create_res.json()["version"]

        # Outcome while DRAFT -> PENDING_REVIEW
        out_draft = await ac.get(f"/api/v1/applications/{app_id}/outcome", headers=maker_headers)
        assert out_draft.status_code == 200
        assert out_draft.json()["outcome"] == "PENDING_REVIEW"
        assert out_draft.json()["can_resubmit"] is False

        # 2. Submit -> SUBMITTED
        sub_res = await ac.post(
            f"/api/v1/applications/{app_id}/submit",
            json={"version": ver},
            headers=maker_headers,
        )
        assert sub_res.status_code == 200
        ver = sub_res.json()["version"]

        # 3. Reviewer requests correction -> REQUIRES_INFO
        req_info = await ac.post(
            f"/api/v1/applications/{app_id}/decisions",
            json={
                "decision": "REQUEST_MORE_INFO",
                "reason": "Full name does not match PAN card; please correct.",
                "reviewer_id": "rev-ret-1",
                "version": ver,
            },
            headers=reviewer_headers,
        )
        assert req_info.status_code == 200
        assert req_info.json()["new_status"] == "REQUIRES_INFO"
        ver = req_info.json()["version"]

        # 4. Outcome API returns NEEDS_CORRECTION with missing_or_invalid_fields & can_resubmit=True
        out_corr = await ac.get(f"/api/v1/applications/{app_id}/outcome", headers=maker_headers)
        assert out_corr.status_code == 200
        odata = out_corr.json()
        assert odata["outcome"] == "NEEDS_CORRECTION"
        assert odata["status"] == "REQUIRES_INFO"
        assert odata["can_resubmit"] is True
        assert odata["support_path"]["available"] is True
        assert len(odata["missing_or_invalid_fields"]) >= 1

        # 5. Security & Lock checks on PATCH:
        # 5a. Cross-tenant PATCH blocked (404)
        cross_patch = await ac.patch(
            f"/api/v1/applications/{app_id}",
            json={"version": ver, "full_name": "Hacked Name"},
            headers=other_headers,
        )
        assert cross_patch.status_code == 404

        # 5b. System-controlled field 'status' rejected (422)
        bad_field_patch = await ac.patch(
            f"/api/v1/applications/{app_id}",
            json={"version": ver, "status": "APPROVED"},
            headers=maker_headers,
        )
        assert bad_field_patch.status_code == 422

        # 5c. Stale version rejected (409)
        stale_patch = await ac.patch(
            f"/api/v1/applications/{app_id}",
            json={"version": 999, "full_name": "Retailer Corrected"},
            headers=maker_headers,
        )
        assert stale_patch.status_code == 409

        # 6. Valid PATCH correction updates full_name while preserving unchanged dob/tax_id/email
        ok_patch = await ac.patch(
            f"/api/v1/applications/{app_id}",
            json={"version": ver, "full_name": "Retailer Corrected"},
            headers=maker_headers,
        )
        assert ok_patch.status_code == 200
        ver = ok_patch.json()["version"]

        pii_res = await ac.get(
            f"/api/v1/applications/{app_id}/pii?purpose=VERIFY_CORRECTION",
            headers=reviewer_headers,
        )
        assert pii_res.status_code == 200
        assert pii_res.json()["full_name"] == "Retailer Corrected"
        assert pii_res.json()["tax_id"] == "ABCDE1234F"

        # 7. Resubmit -> SUBMITTED -> Approve -> APPROVED
        resub = await ac.post(
            f"/api/v1/applications/{app_id}/submit",
            json={"version": ver},
            headers=maker_headers,
        )
        assert resub.status_code == 200
        ver = resub.json()["version"]

        approve = await ac.post(
            f"/api/v1/applications/{app_id}/decisions",
            json={
                "decision": "APPROVE",
                "reason": "Corrected details verified cleanly.",
                "reviewer_id": "rev-ret-1",
                "version": ver,
            },
            headers=reviewer_headers,
        )
        assert approve.status_code == 200
        assert approve.json()["new_status"] == "APPROVED"

        out_final = await ac.get(f"/api/v1/applications/{app_id}/outcome", headers=maker_headers)
        assert out_final.status_code == 200
        assert out_final.json()["outcome"] == "APPROVED"
        assert out_final.json()["can_resubmit"] is False

        # 8. PATCH blocked once APPROVED (409)
        locked_patch = await ac.patch(
            f"/api/v1/applications/{app_id}",
            json={"version": approve.json()["version"], "full_name": "Another Edit"},
            headers=maker_headers,
        )
        assert locked_patch.status_code == 409


@pytest.mark.asyncio
async def test_rejected_outcome_blocks_resubmission_and_exposes_support_path():
    maker_token = auth_service.create_jwt_token("maker-rej", "tenant_rej", "API_CLIENT")
    reviewer_token = auth_service.create_jwt_token("rev-rej", "tenant_rej", "REVIEWER")
    maker_headers = {"Authorization": f"Bearer {maker_token}", "X-Tenant-ID": "tenant_rej"}
    reviewer_headers = {"Authorization": f"Bearer {reviewer_token}", "X-Tenant-ID": "tenant_rej"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        c = await ac.post(
            "/api/v1/applications",
            json={"full_name": "Rejected User", "dob": "1991-01-01", "tax_id": "ABCDE1234F"},
            headers=maker_headers,
        )
        app_id = c.json()["id"]
        ver = c.json()["version"]

        s = await ac.post(f"/api/v1/applications/{app_id}/submit", json={"version": ver}, headers=maker_headers)
        ver = s.json()["version"]

        r = await ac.post(
            f"/api/v1/applications/{app_id}/decisions",
            json={
                "decision": "REJECT",
                "reason": "Confirmed forged identity document.",
                "reviewer_id": "rev-rej",
                "version": ver,
            },
            headers=reviewer_headers,
        )
        assert r.status_code == 200
        ver = r.json()["version"]

        out_rej = await ac.get(f"/api/v1/applications/{app_id}/outcome", headers=maker_headers)
        assert out_rej.status_code == 200
        rdata = out_rej.json()
        assert rdata["outcome"] == "REJECTED"
        assert rdata["can_resubmit"] is False
        assert rdata["support_path"]["available"] is True
        assert rdata["support_path"]["type"] == "COMPLIANCE_APPEAL"

        # Resubmission from REJECTED is blocked
        bad_resub = await ac.post(f"/api/v1/applications/{app_id}/submit", json={"version": ver}, headers=maker_headers)
        assert bad_resub.status_code == 422
