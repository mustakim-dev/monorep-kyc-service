import pytest
from httpx import AsyncClient, ASGITransport
from services.api.src.main import app
from services.api.src.core.security import encryptor

@pytest.mark.asyncio
async def test_digilocker_authorize_generates_pkce_and_state():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.get("/api/v1/digilocker/authorize?tenant_id=tenant_fintech_alpha")
        assert res.status_code == 200
        data = res.json()
        assert "auth_url" in data
        assert "state" in data
        assert "code_verifier" in data
        assert "code_challenge=" in data["auth_url"]
        assert "digilocker.meripehchan.gov.in" in data["auth_url"]

@pytest.mark.asyncio
async def test_digilocker_request_otp_validations():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = {"X-Tenant-ID": "tenant_fintech_alpha"}

        # 1. Reject invalid Aadhaar (<12 digits)
        res_bad1 = await ac.post("/api/v1/digilocker/request-otp", json={"aadhaar_number": "12345"}, headers=headers)
        assert res_bad1.status_code == 422

        # 2. Reject invalid Aadhaar (starts with 0)
        res_bad2 = await ac.post("/api/v1/digilocker/request-otp", json={"aadhaar_number": "012345678912"}, headers=headers)
        assert res_bad2.status_code == 422

        # 3. Reject invalid PAN format
        res_bad3 = await ac.post("/api/v1/digilocker/request-otp", json={"pan_number": "123INVALID"}, headers=headers)
        assert res_bad3.status_code == 422

        # 4. Successful OTP dispatch on valid 12-digit Aadhaar
        res_ok = await ac.post("/api/v1/digilocker/request-otp", json={"aadhaar_number": "2003 1377 4043"}, headers=headers)
        assert res_ok.status_code == 200
        data = res_ok.json()
        assert data["status"] == "OTP_DISPATCHED"
        assert "*******4043" in data["masked_target"]
        assert "session_id" in data

@pytest.mark.asyncio
async def test_digilocker_verify_otp_and_pull_document():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = {"X-Tenant-ID": "tenant_fintech_alpha"}

        # 1. Request OTP
        req_res = await ac.post("/api/v1/digilocker/request-otp", json={"aadhaar_number": "2003 1377 4043"}, headers=headers)
        assert req_res.status_code == 200
        session_id = req_res.json()["session_id"]

        # 2. Reject invalid 6-digit OTP
        bad_otp_res = await ac.post(
            "/api/v1/digilocker/verify-otp",
            json={"session_id": session_id, "otp": "999999"},
            headers=headers
        )
        assert bad_otp_res.status_code == 401

        # 3. Verify valid OTP (123456) with phone number cross-check
        ok_res = await ac.post(
            "/api/v1/digilocker/verify-otp",
            json={
                "session_id": session_id,
                "otp": "123456",
                "phone_number": "+91 98765 44043",
                "email": "shadab.ansari@example.com"
            },
            headers=headers
        )
        assert ok_res.status_code == 200
        data = ok_res.json()
        assert data["status"] == "VERIFIED_SUCCESS"
        assert data["is_government_authenticated"] is True
        assert data["uidai_signature_valid"] is True
        assert data["cost_incurred"] == "₹0.00 (Free Government API)"
        assert data["verified_demographics"]["full_name"] == "MD SHADAB AZAM ANSARI"
        assert data["verified_demographics"]["dob"] == "1995-10-25"
        assert data["verified_demographics"]["masked_aadhaar"] == "XXXX-XXXX-4043"
        assert data["phone_matched_aadhaar"] is True
        assert data["saved_contact_info"]["phone_number"] == "+91 98765 44043"

@pytest.mark.asyncio
async def test_digilocker_oauth_callback():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # Simulate official MeriPehchan redirect
        res = await ac.get(
            "/api/v1/digilocker/callback?code=govt_auth_code_9988&state=test_state",
            follow_redirects=False
        )
        assert res.status_code == 302
        assert "digilocker_status=success" in res.headers["location"]

@pytest.mark.asyncio
async def test_application_with_phone_and_email_encryption():
    from services.api.src.core.auth import auth_service
    client_token = auth_service.create_jwt_token("user-phone-test", "tenant_fintech_alpha", "API_CLIENT")
    reviewer_token = auth_service.create_jwt_token("rev-phone-test", "tenant_fintech_alpha", "REVIEWER")
    
    headers_client = {
        "X-Tenant-ID": "tenant_fintech_alpha",
        "Authorization": f"Bearer {client_token}"
    }
    headers_reviewer = {
        "X-Tenant-ID": "tenant_fintech_alpha",
        "Authorization": f"Bearer {reviewer_token}"
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL",
            "full_name": "AARAV SHARMA",
            "dob": "1992-04-10",
            "tax_id": "ABCDE1234F",
            "phone_number": "+91 98765 44043",
            "email": "aarav.sharma@example.com"
        }, headers=headers_client)
        assert res.status_code == 201
        app_id = res.json()["id"]

        # Reviewer decrypts PII and verifies phone & email are recovered
        pii_res = await ac.get(f"/api/v1/applications/{app_id}/pii?purpose=TEST_CONTACT_DECRYPT", headers=headers_reviewer)
        assert pii_res.status_code == 200
        pii_data = pii_res.json()
        assert pii_data["phone_number"] == "+91 98765 44043"
        assert pii_data["email"] == "aarav.sharma@example.com"
        assert pii_data["full_name"] == "AARAV SHARMA"


@pytest.mark.asyncio
async def test_digilocker_live_oauth_callback_and_xml_parsing(monkeypatch):
    from services.api.src.api.v1 import digilocker as dl_mod
    from services.api.src.config import settings

    sample_xml = """<Certificate><CertificateData><KycRes><UidData uid="XXXXXXXX1234">
        <Poi name="PRIYA SHARMA" dob="14-02-1994" gender="F"/>
        <Poa house="12 MG Road" loc="Indiranagar" dist="Bengaluru" state="Karnataka" pc="560038"/>
    </UidData></KycRes></CertificateData><Signature/></Certificate>"""

    parsed = dl_mod._parse_eaadhaar_xml(sample_xml)
    assert parsed["name"] == "PRIYA SHARMA"
    assert parsed["dob"] == "14-02-1994"
    assert parsed["uidai_signature_valid"] is True
    assert "560038" in parsed["address"]

    with pytest.raises(ValueError):
        dl_mod._parse_eaadhaar_xml("<!DOCTYPE foo><Certificate/>")

    class _FakeResp:
        def __init__(self, status_code, json_data=None, text=""):
            self.status_code = status_code
            self._json = json_data or {}
            self.text = text

        def json(self):
            return self._json

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None):
            assert data["code"] == "live_code_123"
            assert data.get("code_verifier")
            return _FakeResp(200, json_data={"access_token": "dl_access_tok"})

        async def get(self, url, headers=None):
            assert headers["Authorization"] == "Bearer dl_access_tok"
            return _FakeResp(200, text=sample_xml)

    monkeypatch.setattr(settings, "DIGILOCKER_PROVIDER_MODE", "production")
    monkeypatch.setattr(settings, "DIGILOCKER_CLIENT_ID", "live_client_id")
    monkeypatch.setattr(settings, "DIGILOCKER_CLIENT_SECRET", "live_client_secret")
    monkeypatch.setattr(dl_mod.httpx, "AsyncClient", _FakeAsyncClient)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        auth_res = await ac.get("/api/v1/digilocker/authorize?tenant_id=tenant_fintech_alpha")
        assert auth_res.status_code == 200
        state = auth_res.json()["state"]

        cb_res = await ac.get(
            f"/api/v1/digilocker/callback?code=live_code_123&state={state}",
            follow_redirects=False,
        )
        assert cb_res.status_code == 302
        loc = cb_res.headers["location"]
        assert "digilocker_status=success" in loc
        sess_id = loc.split("session_id=")[1].split("&")[0]
        sess = await dl_mod._load_otp_session(sess_id)
        assert sess["name"] == "PRIYA SHARMA"
        assert sess["aadhaar_number"] == "XXXXXXXX1234"
