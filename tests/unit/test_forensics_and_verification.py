import io
import pytest
from PIL import Image, PngImagePlugin
from httpx import AsyncClient, ASGITransport

from services.api.src.main import app
from services.api.src.core.auth import auth_service
from services.api.src.core.forensics import forensics_engine, DocumentForensicsEngine
from services.api.src.core.providers import PanVerificationProvider

def create_synthetic_card_image(text_software: str = None, width: int = 856, height: int = 540) -> bytes:
    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    buf = io.BytesIO()
    if text_software:
        info = PngImagePlugin.PngInfo()
        info.add_text("Software", text_software)
        img.save(buf, format="PNG", pnginfo=info)
    else:
        img.save(buf, format="PNG")
    return buf.getvalue()

def test_forensics_engine_clean_card():
    """Verify clean image with standard dimensions has zero tamper flags."""
    raw = create_synthetic_card_image()
    rep = forensics_engine.analyze_image_bytes(
        image_bytes=raw,
        filename="pan.png",
        expected_doc_type="PAN",
        pan_number="ABCDS1234F",
        applicant_name="RAHUL SHARMA"
    )
    assert not rep.is_tampered
    assert rep.verdict == "CLEAN"
    assert rep.tamper_score == 0
    assert rep.surname_match is True
    assert rep.image_metadata["aspect_ratio"] == round(856 / 540, 3)

def test_forensics_engine_detects_photoshop_tampering():
    """Verify Photoshop metadata signature triggers tamper flag."""
    raw = create_synthetic_card_image(text_software="Adobe Photoshop CC 2024")
    rep = forensics_engine.analyze_image_bytes(
        image_bytes=raw,
        filename="pan_edited.png",
        expected_doc_type="PAN",
        pan_number="ABCDE1234F",
        applicant_name="RAHUL SHARMA"
    )
    assert rep.is_tampered
    assert rep.verdict == "TAMPERED"
    assert rep.tamper_score >= 60
    assert any("Photoshop" in f.message for f in rep.flags)

def test_forensics_engine_pan_surname_mismatch():
    """Verify 5th char of PAN mismatch against applicant surname is flagged."""
    raw = create_synthetic_card_image()
    # Applicant surname is 'VERMA' (starts with V), but PAN 5th char is 'S'
    rep = forensics_engine.analyze_image_bytes(
        image_bytes=raw,
        filename="pan.png",
        expected_doc_type="PAN",
        pan_number="ABCD" + "S" + "1234F",
        applicant_name="AMIT VERMA"
    )
    assert rep.surname_match is False
    assert any(f.code == "FORENSIC_PAN_SURNAME_MISMATCH" for f in rep.flags)

@pytest.mark.asyncio
async def test_verification_rejects_without_uploaded_document():
    """Verify that an application cannot be verified without having uploaded a document first."""
    tenant_id = "tenant_test_prereq"
    token = auth_service.create_jwt_token(user_id="user1", tenant_id=tenant_id, role="API_CLIENT")
    headers = {"Authorization": f"Bearer {token}", "X-Tenant-ID": tenant_id}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # Create application
        create_res = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL",
            "full_name": "AJAY DEVGAN",
            "dob": "1980-01-01",
            "tax_id": "ABCDE1234F"
        }, headers=headers)
        assert create_res.status_code == 201
        app_id = create_res.json()["id"]

        # Attempt verification BEFORE document upload -> MUST FAIL WITH 400
        verif_res = await ac.post(f"/api/v1/applications/{app_id}/verifications", json={"document_type": "PAN"}, headers=headers)
        assert verif_res.status_code == 400
        assert "Document upload required" in verif_res.json()["detail"]

@pytest.mark.asyncio
async def test_pan_provider_sandbox_and_transparency():
    """Verify PAN provider returns rich transparency data in sandbox mode."""
    provider = PanVerificationProvider(mode="sandbox")
    res = await provider.verify({"tax_id": "ABCDE1234F", "full_name": "ROHIT SHARMA"})
    assert res.status == "SUCCESS"
    assert res.execution_mode == "sandbox"
    assert res.raw_response["status"] == "OPERATIVE"
    assert res.raw_response["seeding_status"] == "LINKED"
    assert "Sandbox" in res.raw_response["government_database"]

@pytest.mark.asyncio
async def test_tampered_document_end_to_end_escalation():
    """Verify that uploading a photoshopped/tampered document escalates risk to HIGH."""
    tenant_id = "tenant_tamper_audit"
    token = auth_service.create_jwt_token(user_id="user-tamper-tester", tenant_id=tenant_id, role="API_CLIENT")
    headers = {"Authorization": f"Bearer {token}", "X-Tenant-ID": tenant_id}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Create application
        create_res = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL",
            "full_name": "ROHIT SHARMA",
            "dob": "1990-05-10",
            "tax_id": "ABCDS1234F"
        }, headers=headers)
        assert create_res.status_code == 201
        app_id = create_res.json()["id"]

        # 2. Upload a photoshopped card
        tampered_bytes = create_synthetic_card_image(text_software="Adobe Photoshop 2024")
        files = {"file": ("pan_edited.png", tampered_bytes, "image/png")}
        data = {"document_type": "PAN"}
        upload_res = await ac.post(
            f"/api/v1/applications/{app_id}/documents/upload",
            files=files,
            data=data,
            headers=headers
        )
        assert upload_res.status_code == 201
        upload_data = upload_res.json()
        assert upload_data["ocr_extracted_data"]["_forensics"]["is_tampered"] is True
        assert upload_data["ocr_extracted_data"]["_forensics"]["verdict"] == "TAMPERED"

        # 3. Submit application
        sub_res = await ac.post(f"/api/v1/applications/{app_id}/submit", json={"version": 1}, headers=headers)
        assert sub_res.status_code == 200

        # 4. Trigger verification -> FLAGGED_TAMPERED
        verif_res = await ac.post(f"/api/v1/applications/{app_id}/verifications", json={"document_type": "PAN"}, headers=headers)
        assert verif_res.status_code == 201
        verif_data = verif_res.json()
        assert verif_data["status"] == "FLAGGED_TAMPERED"
        assert verif_data["response_payload"]["document_authenticity"]["is_tampered"] is True

        # 5. Assess risk -> High risk tier with RSK-DOC-003 triggered
        risk_res = await ac.post(f"/api/v1/applications/{app_id}/risk-assessment", headers=headers)
        assert risk_res.status_code == 200
        risk_data = risk_res.json()
        assert risk_data["risk_tier"] == "HIGH"
        assert any(sig["rule_id"] == "RSK-DOC-003" for sig in risk_data["signals"])
