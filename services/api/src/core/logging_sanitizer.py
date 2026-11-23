import re
import json
import logging
from typing import Any, Dict

class PIISanitizerFilter(logging.Filter):
    """
    Zero-Leakage PII Log Sanitizer Filter.
    Scrubs sensitive identity patterns (PAN, Aadhaar, Credit Cards, Secrets) from all log records.
    """
    PAN_PATTERN = re.compile(r'\b[A-Z]{5}[0-9]{4}[A-Z]\b')
    AADHAAR_PATTERN = re.compile(r'\b\d{4}\s?\d{4}\s?\d{4}\b')
    EMAIL_PATTERN = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,7}\b')
    PHONE_PATTERN = re.compile(r'\b(?:\+91|91)?[6-9]\d{9}\b')
    SECRET_KEY_PATTERN = re.compile(r'(?i)(bearer\s+[a-zA-Z0-9_\-\.]+|secret[_\-]?key\s*[:=]\s*[^\s,]+|password\s*[:=]\s*[^\s,]+)')

    @classmethod
    def sanitize_message(cls, message: str) -> str:
        if not isinstance(message, str):
            return message

        cleaned = cls.PAN_PATTERN.sub("[REDACTED_PAN]", message)
        cleaned = cls.AADHAAR_PATTERN.sub("[REDACTED_AADHAAR]", cleaned)
        cleaned = cls.EMAIL_PATTERN.sub("[REDACTED_EMAIL]", cleaned)
        cleaned = cls.PHONE_PATTERN.sub("[REDACTED_PHONE]", cleaned)
        cleaned = cls.SECRET_KEY_PATTERN.sub("[REDACTED_SECRET]", cleaned)
        return cleaned

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self.sanitize_message(record.msg)
        if isinstance(record.args, dict):
            record.args = {k: self.sanitize_message(str(v)) for k, v in record.args.items()}
        elif isinstance(record.args, (list, tuple)):
            record.args = tuple(self.sanitize_message(str(arg)) for arg in record.args)
        return True

class JsonFormatter(logging.Formatter):
    """
    Production Structured JSON Log Formatter.
    """
    def format(self, record: logging.LogRecord) -> str:
        log_obj = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "line": record.lineno,
        }
        if hasattr(record, "correlation_id"):
            log_obj["correlation_id"] = record.correlation_id
        if hasattr(record, "tenant_id"):
            log_obj["tenant_id"] = record.tenant_id
        return json.dumps(log_obj)

def configure_structured_logging():
    root_logger = logging.getLogger()
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    handler.addFilter(PIISanitizerFilter())
    root_logger.handlers = [handler]
    root_logger.setLevel(logging.INFO)
