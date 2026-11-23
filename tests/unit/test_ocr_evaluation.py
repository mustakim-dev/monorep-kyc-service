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
