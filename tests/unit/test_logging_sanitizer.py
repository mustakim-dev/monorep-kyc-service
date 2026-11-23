import pytest
import logging
from services.api.src.core.logging_sanitizer import PIISanitizerFilter

def test_pii_sanitizer_redacts_pan():
    raw_message = "Processing customer PAN ABCDE1234F for verification"
    cleaned = PIISanitizerFilter.sanitize_message(raw_message)
    assert "ABCDE1234F" not in cleaned
    assert "[REDACTED_PAN]" in cleaned

def test_pii_sanitizer_redacts_aadhaar():
    raw_message = "Received Aadhaar card number 1234 5678 9012 from upload"
    cleaned = PIISanitizerFilter.sanitize_message(raw_message)
    assert "1234 5678 9012" not in cleaned
    assert "[REDACTED_AADHAAR]" in cleaned

def test_pii_sanitizer_redacts_bearer_token_and_secrets():
    raw_message = "Authorization: Bearer secret_jwt_token_12345.xyz.abc"
    cleaned = PIISanitizerFilter.sanitize_message(raw_message)
    assert "secret_jwt_token_12345" not in cleaned
    assert "[REDACTED_SECRET]" in cleaned

def test_logging_filter_applies_to_log_record():
    sanitizer = PIISanitizerFilter()
    record = logging.LogRecord(
        name="test_logger",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="Tax ID ABCDE1234F verified successfully",
        args=(),
        exc_info=None
    )
    sanitizer.filter(record)
    assert "ABCDE1234F" not in record.msg
    assert "[REDACTED_PAN]" in record.msg
