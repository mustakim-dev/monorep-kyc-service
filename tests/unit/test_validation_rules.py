import pytest
from services.api.src.core.validation_rules import validation_engine

def test_validation_engine_passes_matching_data():
    form_data = {
        "tax_id": "ABCDE1234F",
        "full_name": "RAHUL KUMAR SHARMA",
        "dob": "1990-08-15"
    }
    ocr_data = {
        "document_number": "ABCDE1234F",
        "full_name": "RAHUL KUMAR SHARMA",
        "dob": "1990-08-15"
    }
    result = validation_engine.evaluate(form_data, ocr_data, "PAN")
    assert result.status == "PASSED"
    assert result.overall_match_score >= 0.95
    assert len(result.violations) == 0

def test_validation_engine_detects_mismatched_tax_id():
    form_data = {
        "tax_id": "ABCDE1234F",
        "full_name": "RAHUL KUMAR SHARMA",
        "dob": "1990-08-15"
    }
    ocr_data = {
        "document_number": "XYZAB9999K", # Different ID
        "full_name": "RAHUL KUMAR SHARMA",
        "dob": "1990-08-15"
    }
    result = validation_engine.evaluate(form_data, ocr_data, "PAN")
    assert result.status == "FAILED"
    violation_rules = [v.rule_id for v in result.violations]
    assert "RULE-DOC-NUM-MISMATCH" in violation_rules

def test_validation_engine_detects_expired_document():
    form_data = {"tax_id": "P1234567", "full_name": "ANANYA VERMA", "dob": "1995-11-22"}
    ocr_data = {"document_number": "P1234567", "full_name": "ANANYA VERMA", "dob": "1995-11-22"}
    result = validation_engine.evaluate(
        form_data,
        ocr_data,
        "PASSPORT",
        expiration_date_str="2020-01-01" # Expired in the past
    )
    assert result.status == "FAILED"
    violation_rules = [v.rule_id for v in result.violations]
    assert "RULE-DOC-EXPIRED" in violation_rules
