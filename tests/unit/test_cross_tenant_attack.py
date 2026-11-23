import pytest
from httpx import AsyncClient, ASGITransport
from services.api.src.main import app
from services.api.src.core.auth import auth_service

@pytest.mark.asyncio
async def test_cross_tenant_header_spoofing_attack_blocked():
    """
    Attack: Attacker authenticates with a valid token for 'tenant_attacker',
    but sends 'X-Tenant-ID: tenant_victim' in an attempt to access victim data.
    Assertion: Must be immediately blocked with HTTP 403 Forbidden.
    """
    attacker_token = auth_service.create_jwt_token(
        user_id="attacker-01",
        tenant_id="tenant_attacker",
        role="TENANT_ADMIN"
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = {
            "Authorization": f"Bearer {attacker_token}",
            "X-Tenant-ID": "tenant_victim"
        }
        response = await ac.get("/api/v1/applications/victim-app-id", headers=headers)
        assert response.status_code == 403
        assert "Security Violation" in response.json()["detail"]

@pytest.mark.asyncio
async def test_forged_signature_token_attack_blocked():
    """
    Attack: Attacker crafts a token with tenant_id='tenant_victim' signed by an arbitrary secret key.
    Assertion: Must be rejected with HTTP 401 Unauthorized.
    """
    forged_token = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJoYWNrZXIiLCJ0ZW5hbnRfaWQiOiJ0ZW5hbnRfdmljdGltIiwicm9sZSI6IlRFTkFOVDBfQURNSU4ifQ.fake_signature"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = {
            "Authorization": f"Bearer {forged_token}",
            "X-Tenant-ID": "tenant_victim"
        }
        response = await ac.get("/api/v1/applications/victim-app-id", headers=headers)
        assert response.status_code == 401

@pytest.mark.asyncio
async def test_rbac_unauthorized_action_blocked():
    """
    Attack: A user with role 'AUDITOR' attempts to submit an approval decision.
    Assertion: Blocked with HTTP 403 Forbidden.
    """
    auditor_token = auth_service.create_jwt_token(
        user_id="auditor-01",
        tenant_id="tenant_alpha",
        role="AUDITOR" # only has read permissions
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = {
            "Authorization": f"Bearer {auditor_token}",
            "X-Tenant-ID": "tenant_alpha"
        }
        decision_payload = {
            "decision": "APPROVED",
            "reason": "Auditor trying to approve directly",
            "reviewer_id": "auditor-01",
            "version": 1
        }
        response = await ac.post(
            "/api/v1/applications/app-1/decisions",
            json=decision_payload,
            headers=headers
        )
        assert response.status_code == 403
        assert "Missing required permission" in response.json()["detail"]
