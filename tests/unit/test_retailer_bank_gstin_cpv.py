import pytest
from httpx import AsyncClient, ASGITransport

from services.api.src.main import app
from services.api.src.core.auth import auth_service


@pytest.mark.asyncio
async def test_retailer_bank_penny_drop_gstin_and_shop_cpv():
    token = auth_service.create_jwt_token("retailer-maker-1", "tenant_fintech_alpha", "API_CLIENT")
    headers = {
        "X-Tenant-ID": "tenant_fintech_alpha",
        "Authorization": f"Bearer {token}",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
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

        # 1. Bank Penny-Drop: valid IFSC + matching name -> SUCCESS & masked account
        bank_ok = await ac.post(
            f"/api/v1/kyc/{app_id}/verify/bank-account",
            json={
                "account_number": "123456789012",
                "ifsc": "HDFC0001234",
                "account_holder_name": "RAHUL KUMAR SHARMA",
            },
            headers=headers,
        )
        assert bank_ok.status_code == 200
        assert bank_ok.json()["status"] == "SUCCESS"
        assert bank_ok.json()["is_valid"] is True
        assert bank_ok.json()["details"]["masked_account"] == "XXXXXXXX9012"

        # Bank Penny-Drop: invalid IFSC -> FAILED
        bank_bad = await ac.post(
            f"/api/v1/kyc/{app_id}/verify/bank-account",
            json={"account_number": "123456789012", "ifsc": "INVALID1234"},
            headers=headers,
        )
        assert bank_bad.status_code == 200
        assert bank_bad.json()["status"] == "FAILED"
        assert bank_bad.json()["is_valid"] is False

        # 2. GSTIN: valid 15-char GSTIN matching applicant PAN ABCDE1234F -> SUCCESS
        gst_ok = await ac.post(
            f"/api/v1/kyc/{app_id}/verify/gstin",
            json={"gstin": "27ABCDE1234F1Z5", "shop_name": "SHARMA TELECOM"},
            headers=headers,
        )
        assert gst_ok.status_code == 200
        assert gst_ok.json()["status"] == "SUCCESS"
        assert gst_ok.json()["is_valid"] is True

        # GSTIN: PAN mismatch -> FAILED
        gst_bad = await ac.post(
            f"/api/v1/kyc/{app_id}/verify/gstin",
            json={"gstin": "27ZZZZZ9999Z1Z5", "shop_name": "OTHER SHOP"},
            headers=headers,
        )
        assert gst_bad.status_code == 200
        assert gst_bad.json()["status"] == "FAILED"

        # 3. Shop CPV: valid geo-tag + PIN -> SUCCESS
        cpv_ok = await ac.post(
            f"/api/v1/kyc/{app_id}/verify/shop-cpv",
            json={
                "shop_name": "SHARMA TELECOM",
                "postal_code": "400001",
                "geo_lat": 19.0760,
                "geo_lon": 72.8777,
                "cpv_officer_id": "fo_mumbai_01",
                "physical_presence_confirmed": True,
            },
            headers=headers,
        )
        assert cpv_ok.status_code == 200
        assert cpv_ok.json()["status"] == "SUCCESS"

        # Shop CPV: invalid Indian PIN -> 422
        cpv_bad_pin = await ac.post(
            f"/api/v1/kyc/{app_id}/verify/shop-cpv",
            json={
                "shop_name": "SHARMA TELECOM",
                "postal_code": "000001",
                "geo_lat": 19.0760,
                "geo_lon": 72.8777,
                "cpv_officer_id": "fo_mumbai_01",
                "physical_presence_confirmed": True,
            },
            headers=headers,
        )
        assert cpv_bad_pin.status_code == 422

        # 4. Audit trail recorded all events with HMAC-SHA256 chain
        audit_res = await ac.get(f"/api/v1/applications/{app_id}/audit-trail", headers=headers)
        assert audit_res.status_code == 200
        assert audit_res.json()["total_events"] >= 6

        # 5. OpenAPI includes all new endpoints
        paths = (await ac.get("/openapi.json")).json()["paths"]
        assert "/api/v1/kyc/{application_id}/verify/bank-account" in paths
        assert "/api/v1/kyc/{application_id}/verify/gstin" in paths
        assert "/api/v1/kyc/{application_id}/verify/shop-cpv" in paths
        assert "/api/v1/kyc/{application_id}/verify/face-liveness" in paths
        assert "/api/v1/kyc/{application_id}/webhooks/bank-verification" in paths


@pytest.mark.asyncio
async def test_face_liveness_and_bank_webhook():
    import io
    import hmac
    import json
    import hashlib
    from PIL import Image
    from services.api.src.config import settings

    token = auth_service.create_jwt_token("retailer-maker-2", "tenant_fintech_alpha", "API_CLIENT")
    headers = {
        "X-Tenant-ID": "tenant_fintech_alpha",
        "Authorization": f"Bearer {token}",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        create_res = await ac.post(
            "/api/v1/applications",
            json={
                "customer_type": "INDIVIDUAL",
                "full_name": "PRIYA SHARMA",
                "dob": "1994-02-14",
                "tax_id": "ABCDE1234F",
            },
            headers=headers,
        )
        app_id = create_res.json()["id"]

        img = Image.new("RGB", (400, 400), color=(240, 240, 240))
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        up_ref = await ac.post(
            f"/api/v1/applications/{app_id}/documents/upload",
            files={"file": ("pan.png", buf.getvalue(), "image/png")},
            data={"document_type": "PAN"},
            headers=headers,
        )
        up_selfie = await ac.post(
            f"/api/v1/applications/{app_id}/documents/upload",
            files={"file": ("selfie.png", buf.getvalue(), "image/png")},
            data={"document_type": "SELFIE"},
            headers=headers,
        )
        ref_id = up_ref.json()["id"]
        selfie_id = up_selfie.json()["id"]

        # 1. Passing face match & liveness
        fm_ok = await ac.post(
            f"/api/v1/kyc/{app_id}/verify/face-liveness",
            json={
                "selfie_document_id": selfie_id,
                "reference_document_id": ref_id,
                "liveness_passed": True,
                "simulated_confidence": 0.95,
            },
            headers=headers,
        )
        assert fm_ok.status_code == 200
        assert fm_ok.json()["status"] == "SUCCESS"
        assert fm_ok.json()["manual_review_fallback"] is False

        # 2. Low confidence triggers manual review fallback
        fm_low = await ac.post(
            f"/api/v1/kyc/{app_id}/verify/face-liveness",
            json={
                "selfie_document_id": selfie_id,
                "reference_document_id": ref_id,
                "liveness_passed": True,
                "simulated_confidence": 0.50,
            },
            headers=headers,
        )
        assert fm_low.status_code == 200
        assert fm_low.json()["status"] == "MANUAL_REVIEW_REQUIRED"
        assert fm_low.json()["manual_review_fallback"] is True

        # 3. Bank webhook with valid HMAC signature
        wh_body = json.dumps({"transaction_ref": "imps_pd_test1", "status": "SUCCESS"}).encode("utf-8")
        sig = hmac.new(settings.AUDIT_HMAC_KEY.encode("utf-8"), wh_body, hashlib.sha256).hexdigest()
        wh_ok = await ac.post(
            f"/api/v1/kyc/{app_id}/webhooks/bank-verification",
            content=wh_body,
            headers={**headers, "Content-Type": "application/json", "X-Feonk-Signature": sig},
        )
        assert wh_ok.status_code == 200
        assert wh_ok.json()["acknowledged"] is True

        # Invalid HMAC signature -> 401
        wh_bad = await ac.post(
            f"/api/v1/kyc/{app_id}/webhooks/bank-verification",
            content=wh_body,
            headers={**headers, "Content-Type": "application/json", "X-Feonk-Signature": "bad_sig"},
        )
        assert wh_bad.status_code == 401


@pytest.mark.asyncio
async def test_business_cin_udyam_and_standard_status_mapping():
    token = auth_service.create_jwt_token("kyb-maker-1", "tenant_kyb_std", "API_CLIENT")
    headers = {"X-Tenant-ID": "tenant_kyb_std", "Authorization": f"Bearer {token}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        create_res = await ac.post(
            "/api/v1/applications",
            json={
                "customer_type": "BUSINESS",
                "full_name": "FEONK RETAILERS PVT LTD",
                "dob": "2020-01-01",
                "tax_id": "ABCDE1234F",
            },
            headers=headers,
        )
        assert create_res.status_code == 201
        app_id = create_res.json()["id"]

        # Standard status before document upload -> PENDING_DOCUMENTS
        tr = await ac.get(f"/api/v1/applications/{app_id}/tracking", headers=headers)
        assert tr.status_code == 200
        assert tr.json()["standard_status"] == "PENDING_DOCUMENTS"

        out = await ac.get(f"/api/v1/applications/{app_id}/outcome", headers=headers)
        assert out.status_code == 200
        assert out.json()["standard_status"] == "PENDING_DOCUMENTS"

        # Create business profile & verify CIN + Udyam
        prof_res = await ac.post(
            f"/api/v1/kyc/{app_id}/business/profile",
            json={
                "legal_name": "FEONK RETAILERS PRIVATE LIMITED",
                "constitution_type": "PRIVATE_LIMITED",
                "cin_or_llpin": "U72900MH2020PTC123456",
                "pan": "ABCDE1234F",
                "registered_address": "101 MG Road, Mumbai 400001",
                "nature_of_business": "Fintech Retail",
            },
            headers=headers,
        )
        assert prof_res.status_code == 201

        cin_ok = await ac.post(
            f"/api/v1/kyc/{app_id}/business/verify-cin",
            json={"cin_or_llpin": "U72900MH2020PTC123456"},
            headers=headers,
        )
        assert cin_ok.status_code == 200
        assert cin_ok.json()["status"] == "SUCCESS"

        udyam_ok = await ac.post(
            f"/api/v1/kyc/{app_id}/business/verify-udyam",
            json={"udyam_number": "UDYAM-MH-01-1234567"},
            headers=headers,
        )
        assert udyam_ok.status_code == 200
        assert udyam_ok.json()["status"] == "SUCCESS"
