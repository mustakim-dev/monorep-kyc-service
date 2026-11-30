import pytest
from httpx import AsyncClient, ASGITransport
from services.api.src.main import app
from services.api.src.core.auth import auth_service


@pytest.mark.asyncio
async def test_business_kyb_full_onboarding_and_bo_graph():
    token = auth_service.create_jwt_token("kyb-maker-01", "tenant_fintech_alpha", "API_CLIENT")
    headers = {
        "X-Tenant-ID": "tenant_fintech_alpha",
        "Authorization": f"Bearer {token}",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Create BUSINESS application
        app_res = await ac.post("/api/v1/applications", json={
            "customer_type": "BUSINESS",
            "full_name": "FEONK TECHNOLOGIES PRIVATE LIMITED",
            "dob": "2020-01-15",
            "tax_id": "AAACC1234F",
        }, headers=headers)
        assert app_res.status_code == 201
        app_id = app_res.json()["id"]

        # 2. Reject GSTIN with mismatched embedded PAN
        bad_gst_res = await ac.post(f"/api/v1/kyc/{app_id}/business/profile", json={
            "legal_name": "FEONK TECHNOLOGIES PRIVATE LIMITED",
            "constitution_type": "PRIVATE_LIMITED",
            "entity_pan": "AAACC1234F",
            "gstin": "27BBBBB9999Z1Z5",
            "nature_of_business": "Financial Software",
        }, headers=headers)
        assert bad_gst_res.status_code == 422

        # 3. Create valid Private Limited business profile
        prof_res = await ac.post(f"/api/v1/kyc/{app_id}/business/profile", json={
            "legal_name": "FEONK TECHNOLOGIES PRIVATE LIMITED",
            "constitution_type": "PRIVATE_LIMITED",
            "entity_pan": "AAACC1234F",
            "gstin": "27AAACC1234F1Z5",
            "cin": "U72900MH2020PTC123456",
            "nature_of_business": "Financial Software",
        }, headers=headers)
        assert prof_res.status_code == 201
        entity_id = prof_res.json()["entity_id"]

        # 4. Register Authorised Signatory / Director
        auth_res = await ac.post(f"/api/v1/kyc/{app_id}/business/authorised-persons", json={
            "full_name": "Rohan Deshmukh",
            "role": "DIRECTOR",
            "pan": "ABCDE1234F",
            "authority_document_ref": "BOARD_RES_2026_01",
        }, headers=headers)
        assert auth_res.status_code == 201
        assert auth_res.json()["role"] == "DIRECTOR"

        # 5. Register Beneficial Owner
        bo_res = await ac.post(f"/api/v1/kyc/{app_id}/business/beneficial-owners", json={
            "full_name": "Rohan Deshmukh",
            "ownership_percentage": 60.0,
            "control_type": "OWNERSHIP",
            "is_direct_owner": True,
        }, headers=headers)
        assert bo_res.status_code == 201

        # 6. Evaluate multi-layer ownership graph
        graph_res = await ac.post(f"/api/v1/kyc/{app_id}/business/ownership-graph", json={
            "edges": [
                {
                    "owner_id": "PERSON_ROHAN",
                    "owner_name": "Rohan Deshmukh",
                    "owner_is_natural_person": True,
                    "target_id": entity_id,
                    "ownership_percentage": 60.0,
                }
            ],
            "has_control_or_smo": False,
        }, headers=headers)
        assert graph_res.status_code == 200
        graph_data = graph_res.json()
        assert graph_data["requires_manual_review"] is False
        assert "PERSON_ROHAN" in graph_data["identified_natural_person_bos"]

        # 7. Enforce Document-Purpose Eligibility Matrix (PAN rejected as OVD_ADDRESS)
        ovd_fail = await ac.post(f"/api/v1/kyc/{app_id}/business/validate-document-purpose", json={
            "document_type": "PAN",
            "purpose": "OVD_ADDRESS",
        }, headers=headers)
        assert ovd_fail.status_code == 422

        ovd_pass = await ac.post(f"/api/v1/kyc/{app_id}/business/validate-document-purpose", json={
            "document_type": "GST_CERTIFICATE",
            "purpose": "BUSINESS_EXISTENCE",
        }, headers=headers)
        assert ovd_pass.status_code == 200
