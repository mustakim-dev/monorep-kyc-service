import pytest
from services.api.src.core.ocr_engine import ocr_engine, DocumentParser

SAMPLE_PAN_TEXT = """
INCOME TAX DEPARTMENT
GOVT OF INDIA
ABCDE1234F
RAHUL KUMAR SHARMA
FATHER NAME: SURESH SHARMA
DATE OF BIRTH: 15/08/1990
"""

SAMPLE_PASSPORT_TEXT = """
PASSPORT
REPUBLIC OF INDIA
P1234567
SURNAME: VERMA
GIVEN NAME: ANANYA
DATE OF BIRTH: 22/11/1995
"""

def test_document_parser_pan():
    fields = DocumentParser.parse_pan(SAMPLE_PAN_TEXT)
    doc_num, conf_num = fields["document_number"]
    dob, conf_dob = fields["dob"]
    name, conf_name = fields["full_name"]

    assert doc_num == "ABCDE1234F"
    assert conf_num >= 0.90
    assert dob == "1990-08-15"
    assert name == "RAHUL KUMAR SHARMA"

def test_ocr_engine_small_tier_high_quality():
    res = ocr_engine.extract("PAN", SAMPLE_PAN_TEXT, simulate_degraded=False)
    assert res.document_type == "PAN"
    assert res.escalated_to_medium is False
    assert res.model_version == "paddleocr-mobile-v4.1"
    assert res.fields["document_number"].value == "ABCDE1234F"
    assert res.overall_confidence >= 0.85

def test_ocr_engine_escalates_to_medium_on_degraded_quality():
    # Simulate degraded image quality where small model confidence drops
    res = ocr_engine.extract("PAN", SAMPLE_PAN_TEXT, simulate_degraded=True)
    assert res.escalated_to_medium is True
    assert res.model_version == "paddleocr-server-v4.1"
    assert res.fields["document_number"].source_model == "medium"

@pytest.mark.asyncio
async def test_ocr_scan_endpoint_extracts_and_returns_forensics():
    from httpx import AsyncClient, ASGITransport
    from services.api.src.main import app
    from PIL import Image
    import io

    img = Image.new("RGB", (856, 540), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        files = {"file": ("pan_test.png", buf.getvalue(), "image/png")}
        data = {"document_type": "PAN"}
        res = await ac.post("/api/v1/ocr/scan", files=files, data=data)
        assert res.status_code == 200
        json_data = res.json()
        assert "extracted_fields" in json_data
        assert "confidence_score" in json_data
        assert "forensics" in json_data
        assert json_data["forensics"]["verdict"] in ["CLEAN", "SUSPICIOUS", "TAMPERED"]

@pytest.mark.asyncio
async def test_aadhaar_pdf_ocr_extraction():
    from httpx import AsyncClient, ASGITransport
    from services.api.src.main import app
    from PIL import Image, ImageDraw
    import io

    img = Image.new("RGB", (856, 540), color=(255, 255, 255))
    d = ImageDraw.Draw(img)
    d.text((50, 40), "GOVERNMENT OF INDIA", fill=(0, 0, 100))
    d.text((50, 160), "AMIT RAJESH VERMA", fill=(0, 0, 0))
    d.text((50, 220), "DOB: 12/04/1988", fill=(0, 0, 0))
    d.text((50, 360), "6789 1234 5678", fill=(0, 0, 0))

    buf = io.BytesIO()
    img.save(buf, format="PDF")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        files = {"file": ("aadhaar_doc.pdf", buf.getvalue(), "application/pdf")}
        data = {"document_type": "AADHAAR"}
        res = await ac.post("/api/v1/ocr/scan", files=files, data=data)
        assert res.status_code == 200
        json_data = res.json()
        assert json_data["extracted_fields"]["document_number"] == "6789 1234 5678"
        assert json_data["extracted_fields"]["dob"] == "1988-04-12"
        assert json_data["extracted_fields"]["full_name"] == "AMIT RAJESH VERMA"
        assert json_data["forensics"]["image_metadata"]["aspect_ratio"] is not None


@pytest.mark.asyncio
async def test_ocr_fails_cleanly_in_production_without_mock_fallback(monkeypatch):
    from httpx import AsyncClient, ASGITransport
    from services.api.src.main import app
    from services.api.src.config import settings
    from PIL import Image
    import io

    img = Image.new("RGB", (856, 540), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    res_direct = ocr_engine.extract_from_bytes(
        "PAN", buf.getvalue(), filename="blank.png", allow_mock_fallback=False
    )
    assert res_direct.extraction_failed is True
    assert res_direct.overall_confidence == 0.0
    assert res_direct.fields == {}
    assert res_direct.model_version == "tesseract-5.5-ocr-failed"

    monkeypatch.setattr(settings, "FEONK_ENV", "production")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.post(
            "/api/v1/ocr/scan",
            files={"file": ("blank_prod.png", buf.getvalue(), "image/png")},
            data={"document_type": "PAN"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["ocr_status"] == "failed"
        assert data["confidence_score"] == 0
        assert data["extracted_fields"] == {}
