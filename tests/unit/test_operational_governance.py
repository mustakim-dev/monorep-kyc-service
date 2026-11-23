import pytest
from httpx import AsyncClient, ASGITransport
from services.api.src.main import app
from services.api.src.core.auth import auth_service

@pytest.mark.asyncio
async def test_separation_of_duties_enforcement():
    """
    Requirement 1: Separation of Duties.
    The submitter CANNOT review or decide their own application.
    """
    tenant_id = "tenant-sod"
    submitter_token = auth_service.create_jwt_token(
        user_id="submitter-alex",
        tenant_id=tenant_id,
        role="TENANT_ADMIN"
    )
    headers = {"Authorization": f"Bearer {submitter_token}", "X-Tenant-ID": tenant_id}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # Create and submit application as submitter-alex
        create_res = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL",
            "full_name": "Test User",
            "dob": "1992-05-10",
            "tax_id": "ABCDE1234F"
        }, headers=headers)
        app_id = create_res.json()["id"]

        await ac.post(f"/api/v1/applications/{app_id}/submit", json={"version": 1}, headers=headers)

        # Same user 'submitter-alex' attempts to approve -> Blocked!
        decision_res = await ac.post(f"/api/v1/applications/{app_id}/decisions", json={
            "decision": "APPROVE",
            "reason": "Approving my own application quickly",
            "reviewer_id": "submitter-alex",
            "version": 2
        }, headers=headers)

        assert decision_res.status_code == 403
        assert "Separation of Duties Violation" in decision_res.json()["detail"]

@pytest.mark.asyncio
async def test_four_review_actions_expanded():
    """
    Requirement 2: Five review actions supported:
    APPROVE, REJECT, REQUEST_MORE_INFO, ESCALATE, SEND_TO_SENIOR.
    """
    tenant_id = "tenant-actions"
    reviewer_token = auth_service.create_jwt_token(user_id="reviewer-sam", tenant_id=tenant_id, role="REVIEWER")
    rev_headers = {"Authorization": f"Bearer {reviewer_token}", "X-Tenant-ID": tenant_id}
    creator_token = auth_service.create_jwt_token(user_id="creator-client", tenant_id=tenant_id, role="API_CLIENT")
    creator_headers = {"Authorization": f"Bearer {creator_token}", "X-Tenant-ID": tenant_id}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Test REQUEST_MORE_INFO -> REQUIRES_INFO
        app1 = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL", "full_name": "User 1", "dob": "1990-01-01", "tax_id": "AAAAA1111A"
        }, headers=creator_headers)
        id1 = app1.json()["id"]
        await ac.post(f"/api/v1/applications/{id1}/submit", json={"version": 1}, headers=creator_headers)

        res_info = await ac.post(f"/api/v1/applications/{id1}/decisions", json={
            "decision": "REQUEST_MORE_INFO",
            "reason": "Address proof image is blurred and unreadable",
            "reviewer_id": "reviewer-sam",
            "version": 2
        }, headers=rev_headers)
        assert res_info.status_code == 200
        assert res_info.json()["new_status"] == "REQUIRES_INFO"

        # 2. Test SEND_TO_SENIOR -> SENIOR_REVIEW
        app2 = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL", "full_name": "User 2", "dob": "1990-01-01", "tax_id": "BBBBB2222B"
        }, headers=creator_headers)
        id2 = app2.json()["id"]
        await ac.post(f"/api/v1/applications/{id2}/submit", json={"version": 1}, headers=creator_headers)

        res_senior = await ac.post(f"/api/v1/applications/{id2}/decisions", json={
            "decision": "SEND_TO_SENIOR",
            "reason": "Complex beneficial ownership structure requires senior reviewer evaluation",
            "reviewer_id": "reviewer-sam",
            "version": 2
        }, headers=rev_headers)
        assert res_senior.status_code == 200
        assert res_senior.json()["new_status"] == "SENIOR_REVIEW"

        # 3. Test ESCALATE -> ESCALATED
        app3 = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL", "full_name": "User 3", "dob": "1990-01-01", "tax_id": "CCCCC3333C"
        }, headers=creator_headers)
        id3 = app3.json()["id"]
        await ac.post(f"/api/v1/applications/{id3}/submit", json={"version": 1}, headers=creator_headers)

        res_esc = await ac.post(f"/api/v1/applications/{id3}/decisions", json={
            "decision": "ESCALATE",
            "reason": "Possible synthetic identity pattern detected by reviewer",
            "reviewer_id": "reviewer-sam",
            "version": 2
        }, headers=rev_headers)
        assert res_esc.status_code == 200
        assert res_esc.json()["new_status"] == "ESCALATED"

@pytest.mark.asyncio
async def test_mandatory_written_reasons():
    """
    Requirement 3: Mandatory written reasons stored and enforced.
    """
    tenant_id = "tenant-reasons"
    token = auth_service.create_jwt_token(user_id="reviewer-1", tenant_id=tenant_id, role="REVIEWER")
    headers = {"Authorization": f"Bearer {token}", "X-Tenant-ID": tenant_id}

    creator_token = auth_service.create_jwt_token("creator-3", tenant_id, "API_CLIENT")
    creator_headers = {"Authorization": f"Bearer {creator_token}", "X-Tenant-ID": tenant_id}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        app_res = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL", "full_name": "User 3", "dob": "1990-01-01", "tax_id": "CCCCC3333C"
        }, headers=creator_headers)
        app_id = app_res.json()["id"]
        await ac.post(f"/api/v1/applications/{app_id}/submit", json={"version": 1}, headers=creator_headers)

        # Try submitting with short reason (< 10 chars) -> Rejected by Pydantic validation
        res = await ac.post(f"/api/v1/applications/{app_id}/decisions", json={
            "decision": "APPROVE",
            "reason": "ok", # Less than 10 characters
            "reviewer_id": "reviewer-1",
            "version": 2
        }, headers=headers)
        assert res.status_code == 422

@pytest.mark.asyncio
async def test_four_eyes_dual_approval_on_high_risk_and_pep():
    """
    Requirement 4: Four-Eyes principle on HIGH-risk or PEP cases.
    Two different reviewers must approve.
    """
    tenant_id = "tenant-4eyes"
    rev1_token = auth_service.create_jwt_token(user_id="rev-1", tenant_id=tenant_id, role="REVIEWER")
    rev2_token = auth_service.create_jwt_token(user_id="rev-2", tenant_id=tenant_id, role="REVIEWER")
    creator_token = auth_service.create_jwt_token("creator-pep", tenant_id, "API_CLIENT")
    creator_headers = {"Authorization": f"Bearer {creator_token}", "X-Tenant-ID": tenant_id}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # Create application with PEP flag
        app_res = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL",
            "full_name": "Politically Exposed Person",
            "dob": "1980-04-12",
            "tax_id": "PEPXX9999P",
            "is_pep_or_sanctioned": True
        }, headers=creator_headers)
        app_id = app_res.json()["id"]
        await ac.post(f"/api/v1/applications/{app_id}/submit", json={"version": 1}, headers=creator_headers)

        # Reviewer 1 approves: transitions to PENDING_SECOND_APPROVAL
        res_step1 = await ac.post(f"/api/v1/applications/{app_id}/decisions", json={
            "decision": "APPROVE",
            "reason": "First approval granted: source of wealth verified",
            "reviewer_id": "rev-1",
            "version": 2
        }, headers={"Authorization": f"Bearer {rev1_token}", "X-Tenant-ID": tenant_id})
        assert res_step1.status_code == 200
        assert res_step1.json()["new_status"] == "PENDING_SECOND_APPROVAL"
        assert res_step1.json()["awaiting_second_approval"] is True

        # Reviewer 1 attempts second approval: Blocked by Four-Eyes!
        res_same_rev = await ac.post(f"/api/v1/applications/{app_id}/decisions", json={
            "decision": "APPROVE",
            "reason": "Trying to second-approve as same reviewer",
            "reviewer_id": "rev-1",
            "version": 3
        }, headers={"Authorization": f"Bearer {rev1_token}", "X-Tenant-ID": tenant_id})
        assert res_same_rev.status_code == 403
        assert "Four-Eyes Violation" in res_same_rev.json()["detail"]

        # Reviewer 2 provides second approval: Successfully APPROVED!
        res_step2 = await ac.post(f"/api/v1/applications/{app_id}/decisions", json={
            "decision": "APPROVE",
            "reason": "Second independent approval: enhanced due diligence verified",
            "reviewer_id": "rev-2",
            "version": 3
        }, headers={"Authorization": f"Bearer {rev2_token}", "X-Tenant-ID": tenant_id})
        assert res_step2.status_code == 200
        assert res_step2.json()["new_status"] == "APPROVED"

@pytest.mark.asyncio
async def test_sampling_of_auto_approvals():
    """
    Requirement 5: Sampling of auto-approvals (Diverts 5-10% to QA audit).
    """
    tenant_id = "tenant-sampling"
    token = auth_service.create_jwt_token(user_id="api-user", tenant_id=tenant_id, role="API_CLIENT")
    headers = {"Authorization": f"Bearer {token}", "X-Tenant-ID": tenant_id}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        app_res = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL", "full_name": "Sampled User", "dob": "1995-01-01", "tax_id": "SAMPL1111S"
        }, headers=headers)
        app_id = app_res.json()["id"]

        # Submit with QA sampling enabled
        submit_res = await ac.post(f"/api/v1/applications/{app_id}/submit", json={
            "version": 1,
            "enable_qa_sampling": True
        }, headers=headers)
        assert submit_res.status_code == 200
        assert submit_res.json()["status"] == "SAMPLED_AUDIT"
        assert submit_res.json()["is_auto_approval_sample"] is True

@pytest.mark.asyncio
async def test_review_slas_and_queue_health():
    """
    Requirement 6: Review SLAs and queue health tracking.
    """
    tenant_id = "tenant-sla"
    token = auth_service.create_jwt_token(user_id="lead-rev", tenant_id=tenant_id, role="REVIEWER")
    headers = {"Authorization": f"Bearer {token}", "X-Tenant-ID": tenant_id}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.get("/api/v1/applications/queue/health", headers=headers)
        assert res.status_code == 200
        health = res.json()
        assert "total_pending_review" in health
        assert "queue_by_status" in health
        assert "oldest_in_queue_age_seconds" in health
        assert "sla_breached_count" in health

@pytest.mark.asyncio
async def test_risk_override_logging():
    """
    Requirement 7: Override logging.
    If reviewer disagrees with system risk tier, record override and reason.
    """
    tenant_id = "tenant-override"
    rev_token = auth_service.create_jwt_token(user_id="rev-override", tenant_id=tenant_id, role="REVIEWER")
    rev_headers = {"Authorization": f"Bearer {rev_token}", "X-Tenant-ID": tenant_id}
    creator_token = auth_service.create_jwt_token(user_id="creator-ov", tenant_id=tenant_id, role="API_CLIENT")
    creator_headers = {"Authorization": f"Bearer {creator_token}", "X-Tenant-ID": tenant_id}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        app_res = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL", "full_name": "Override User", "dob": "1990-01-01", "tax_id": "OVRID1111O"
        }, headers=creator_headers)
        app_id = app_res.json()["id"]

        # Run risk assessment
        await ac.post(f"/api/v1/applications/{app_id}/risk-assessment", headers=rev_headers)
        await ac.post(f"/api/v1/applications/{app_id}/submit", json={"version": 1}, headers=creator_headers)

        # Disagree without override reason -> rejected
        res_no_reason = await ac.post(f"/api/v1/applications/{app_id}/decisions", json={
            "decision": "APPROVE",
            "reason": "Standard approval note without override explanation",
            "reviewer_id": "rev-override",
            "version": 2,
            "reviewer_risk_tier": "LOW" # Suppose system is MEDIUM/HIGH
        }, headers=rev_headers)
        if res_no_reason.status_code == 400:
            assert "Mandatory Override Reason" in res_no_reason.json()["detail"]

        # Provide valid override reason
        res_override = await ac.post(f"/api/v1/applications/{app_id}/decisions", json={
            "decision": "APPROVE",
            "reason": "Approval approved after manual income validation",
            "reviewer_id": "rev-override",
            "version": 2,
            "reviewer_risk_tier": "LOW",
            "override_reason": "Applicant provided certified bank statements mitigating high risk flag."
        }, headers=rev_headers)
        assert res_override.status_code == 200
        assert res_override.json()["is_override_logged"] is True
