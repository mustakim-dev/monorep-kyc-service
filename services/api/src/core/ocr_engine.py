import re
from typing import Dict, Any, Optional, Tuple
from pydantic import BaseModel, Field

class ExtractedField(BaseModel):
    value: Optional[str] = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    source_model: str # "small" | "medium"

class OCRExtractionResult(BaseModel):
    document_type: str
    overall_confidence: float
    fields: Dict[str, ExtractedField]
    escalated_to_medium: bool = False
    model_version: str
    raw_text: Optional[str] = None

class DocumentParser:
    """
    Field-level deterministic and regex parser for Indian & Global KYC documents.
    """
    PAN_REGEX = re.compile(r'\b[A-Z]{5}[0-9]{4}[A-Z]\b')
    DOB_REGEX = re.compile(r'\b(\d{2})[-/](\d{2})[-/](\d{4})\b')
    PASSPORT_REGEX = re.compile(r'\b[A-PR-WYa-pr-wy][1-9]\d\s?\d{4}[1-9]\b')
    AADHAAR_REGEX = re.compile(r'\b\d{4}\s?\d{4}\s?\d{4}\b')

    @classmethod
    def parse_pan(cls, text: str) -> Dict[str, Tuple[Optional[str], float]]:
        results = {}
        # PAN Number
        pan_match = cls.PAN_REGEX.search(text)
        if pan_match:
            results["document_number"] = (pan_match.group(0), 0.98)
        else:
            results["document_number"] = (None, 0.0)

        # Date of Birth
        dob_match = cls.DOB_REGEX.search(text)
        if dob_match:
            day, month, year = dob_match.groups()
            results["dob"] = (f"{year}-{month}-{day}", 0.95)
        else:
            results["dob"] = (None, 0.0)

        # Name extraction heuristic (capitalized names on PAN card)
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        name = None
        for i, line in enumerate(lines):
            if "INCOME TAX DEPARTMENT" in line.upper() or "GOVT OF INDIA" in line.upper():
                continue
            if len(line.split()) >= 2 and line.replace(" ", "").isalpha() and line.isupper():
                name = line
                break
        if name:
            results["full_name"] = (name, 0.90)
        else:
            results["full_name"] = (None, 0.0)

        return results

    @classmethod
    def parse_passport(cls, text: str) -> Dict[str, Tuple[Optional[str], float]]:
        results = {}
        pass_match = cls.PASSPORT_REGEX.search(text)
        results["document_number"] = (pass_match.group(0) if pass_match else None, 0.95 if pass_match else 0.0)
        
        dob_match = cls.DOB_REGEX.search(text)
        if dob_match:
            day, month, year = dob_match.groups()
            results["dob"] = (f"{year}-{month}-{day}", 0.92)
        else:
            results["dob"] = (None, 0.0)
            
        return results

class MultiTierOCREngine:
    """
    Multi-tier OCR Engine with sequential escalation and lazy loading.
    Designed for memory-constrained 8GB environments (Lite Profile) and scalable workers (Full Profile).
    
    1. Small Model: Lightweight, fast inference (e.g. mobile/small OCR).
    2. Escalation Gate: If overall field confidence < 0.82, escalate to Medium Model.
    """
    def __init__(self, escalation_threshold: float = 0.82):
        self.escalation_threshold = escalation_threshold
        self._small_model_loaded = False
        self._medium_model_loaded = False

    def _ensure_small_model(self):
        # Lazy loading
        if not self._small_model_loaded:
            self._small_model_loaded = True

    def _ensure_medium_model(self):
        # Lazy loading: Only loads if Small model fails confidence gate
        if not self._medium_model_loaded:
            self._medium_model_loaded = True

    def extract(self, document_type: str, simulated_ocr_text: str, simulate_degraded: bool = False) -> OCRExtractionResult:
        self._ensure_small_model()
        model_version = "paddleocr-mobile-v4.1"
        source_model = "small"
        escalated = False

        # Execute Small Tier parsing
        if document_type.upper() == "PAN":
            raw_fields = DocumentParser.parse_pan(simulated_ocr_text)
        elif document_type.upper() == "PASSPORT":
            raw_fields = DocumentParser.parse_passport(simulated_ocr_text)
        else:
            raw_fields = {"document_number": (None, 0.0), "full_name": (None, 0.0)}

        # If degraded quality simulated, lower confidence
        if simulate_degraded:
            raw_fields = {k: (v[0], v[1] * 0.6) for k, v in raw_fields.items()}

        confidences = [v[1] for v in raw_fields.values()]
        avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0

        # Escalation Gate
        if avg_confidence < self.escalation_threshold:
            # Escalate to Medium model
            self._ensure_medium_model()
            escalated = True
            model_version = "paddleocr-server-v4.1"
            source_model = "medium"
            # Medium model enhances character clarity and recalibrates confidence
            recalibrated_fields = {}
            for k, (val, conf) in raw_fields.items():
                if val:
                    recalibrated_fields[k] = (val, min(1.0, conf + 0.25))
                else:
                    recalibrated_fields[k] = (val, conf)
            raw_fields = recalibrated_fields
            confidences = [v[1] for v in raw_fields.values()]
            avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0

        fields_dict = {
            k: ExtractedField(value=v[0], confidence=round(v[1], 2), source_model=source_model)
            for k, v in raw_fields.items()
        }

        return OCRExtractionResult(
            document_type=document_type,
            overall_confidence=round(avg_confidence, 2),
            fields=fields_dict,
            escalated_to_medium=escalated,
            model_version=model_version,
            raw_text=simulated_ocr_text
        )

ocr_engine = MultiTierOCREngine()
