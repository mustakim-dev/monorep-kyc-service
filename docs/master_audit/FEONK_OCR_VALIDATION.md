# FEONK OCR Validation

**Module:** `services/api/src/core/ocr_engine.py` (`MultiTierOCREngine`, `DocumentParser`)

## Architecture & Safeguards
- **PDF & Image Pipeline:** `pdfplumber` (digital text) + `pypdfium2` (rasterization at `scale=2.5`) + `Tesseract 5.5` (`--oem 1 -l eng`) with non-white margin cropping and multi-PSM (`6, 3, 11`).
- **Tier Escalation:** `extract()` escalates from `paddleocr-mobile-v4.1` (`small`) to `paddleocr-server-v4.1` (`medium`) when average confidence `< 0.82`.
- **Production Failure Handling:** When `FEONK_ENV == "production"` (or `allow_mock_fallback=False`) and no readable fields are extracted, returns `extraction_failed=True`, `overall_confidence=0.0`, `model_version="tesseract-5.5-ocr-failed"`, and persists `ocr_status="failed"` (never fabricates mock fields).
- **Observed Evaluation:** `test_ocr_evaluation.py` verifies PAN parsing (`ABCDE1234F`, `1990-08-15`), Aadhaar PDF extraction (`6789 1234 5678`, `AMIT RAJESH VERMA`, `1988-04-12`), escalation, and production failure handling.
