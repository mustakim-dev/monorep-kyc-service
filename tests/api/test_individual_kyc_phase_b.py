import pytest
from httpx import AsyncClient, ASGITransport
from services.api.src.main import app
from services.api.src.core.auth import auth_service


@pytest.mark.asyncio
async def test_address_consent_ckyc_and_vcip_flows():
    token = auth_service.create_jwt_token("ind-user-01", "tenant_fintech_alpha", "API_CLIENT")
    headers = {
        "X-Tenant-ID": "tenant_fintech_alpha",
        "Authorization": f"Bearer {token}",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Create individual application
        app_res = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL",
            "full_name": "PRIYA NAIR",
            "dob": "1994-06-20",
            "tax_id": "ABCDE1234F",
        }, headers=headers)
        assert app_res.status_code == 201
        app_id = app_res.json()["id"]

        # 2. Invalid Indian PIN code rejected (000001 -> 422)
        bad_addr = await ac.post(f"/api/v1/kyc/{app_id}/individual/address", json={
            "address_type": "CURRENT",
            "address_line_1": "12 MG Road",
            "city": "Mumbai",
            "state_code": "MH",
            "postal_code": "000001",
            "country_code": "IN",
        }, headers=headers)
        assert bad_addr.status_code == 422

        # 3. Valid Indian PIN code accepted (400001 -> 201)
        ok_addr = await ac.post(f"/api/v1/kyc/{app_id}/individual/address", json={
            "address_type": "CURRENT",
            "address_line_1": "12 MG Road",
            "city": "Mumbai",
            "state_code": "MH",
            "postal_code": "400001",
            "country_code": "IN",
        }, headers=headers)
        assert ok_addr.status_code == 201
        assert ok_addr.json()["postal_code"] == "400001"

        # 4. IND-009: CKYCR lookup MUST fail (403) when consent is missing
        ckyc_no_consent = await ac.post(f"/api/v1/kyc/{app_id}/verify/ckyc", json={
            "pan_or_id": "ABCDE1234F",
        }, headers=headers)
        assert ckyc_no_consent.status_code == 403

        # 5. Capture DPDP Consent for CKYCR_RETRIEVAL
        consent_res = await ac.post(f"/api/v1/kyc/{app_id}/consents", json={
            "purpose": "CKYCR_RETRIEVAL",
            "notice_version": "dpdp-v2.0",
            "consent_status": True,
        }, headers=headers)
        assert consent_res.status_code == 201
        consent_id = consent_res.json()["consent_id"]

        # 6. IND-008: CKYCR lookup succeeds with active consent
        ckyc_ok = await ac.post(f"/api/v1/kyc/{app_id}/verify/ckyc", json={
            "pan_or_id": "ABCDE1234F",
        }, headers=headers)
        assert ckyc_ok.status_code == 200
        assert ckyc_ok.json()["status"] == "CKYCR_RECORD_RETRIEVED"

        # 7. Withdraw consent -> subsequent CKYCR lookup blocked (403)
        wd_res = await ac.post(f"/api/v1/kyc/{app_id}/consents/{consent_id}/withdraw", headers=headers)
        assert wd_res.status_code == 200
        assert wd_res.json()["consent_status"] is False

        ckyc_after_wd = await ac.post(f"/api/v1/kyc/{app_id}/verify/ckyc", json={
            "pan_or_id": "ABCDE1234F",
        }, headers=headers)
        assert ckyc_after_wd.status_code == 403

        # 8. IND-011: V-CIP liveness failure escalates; pass completes
        v_start1 = await ac.post(f"/api/v1/kyc/{app_id}/verify/vcip/start", json={
            "officer_id": "vcip-officer-01",
            "geo_lat": 19.0760,
            "geo_lon": 72.8777,
        }, headers=headers)
        assert v_start1.status_code == 201
        sess1 = v_start1.json()["session_id"]

        v_fail = await ac.post(f"/api/v1/kyc/{app_id}/verify/vcip/complete", json={
            "session_id": sess1,
            "liveness_passed": False,
            "in_india": True,
            "recording_reference": "s3://vcip/rec_fail.mp4",
        }, headers=headers)
        assert v_fail.status_code == 200
        assert v_fail.json()["status"] == "ESCALATED"
        assert v_fail.json()["escalated"] is True

        v_start2 = await ac.post(f"/api/v1/kyc/{app_id}/verify/vcip/start", json={
            "officer_id": "vcip-officer-01",
        }, headers=headers)
        sess2 = v_start2.json()["session_id"]

        v_ok = await ac.post(f"/api/v1/kyc/{app_id}/verify/vcip/complete", json={
            "session_id": sess2,
            "liveness_passed": True,
            "in_india": True,
            "recording_reference": "s3://vcip/rec_ok.mp4",
        }, headers=headers)
        assert v_ok.status_code == 200
        assert v_ok.json()["status"] == "COMPLETED"
        assert v_ok.json()["escalated"] is False
