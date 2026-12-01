from fastapi import APIRouter, UploadFile, File, Form, HTTPException, status
from pydantic import BaseModel, Field
from typing import Dict, Any, Optional

from services.api.src.core.ocr_engine import ocr_engine, DocumentParser
from services.api.src.core.forensics import forensics_engine
from services.api.src.core.virus_scanner import virus_scanner
import hashlib

router = APIRouter(prefix="/ocr", tags=["AI Document OCR & Auto-Fill"])

class OCRScanResponse(BaseModel):
    document_type: str
    ocr_status: str = "completed"
    extracted_fields: Dict[str, Optional[str]]
    confidence_score: int
    model_version: str
    raw_text: Optional[str] = None
    forensics: Dict[str, Any]

@router.post("/scan", response_model=OCRScanResponse)
async def scan_and_extract_document(
    file: UploadFile = File(..., description="Document image (PAN, Aadhaar, Passport)"),
    document_type: str = Form("PAN", description="Document type: PAN, AADHAAR, PASSPORT")
):
    """
    AI OCR Extraction & Form Pre-Fill Endpoint.
    Scans an uploaded document image with Tesseract 5.5 OCR and DocumentParser,
    extracts identity attributes (Full Name, Date of Birth, Document Number),
    runs forensic tamper analysis, and returns structured data to auto-fill the KYC form.
    """
    content = await file.read()
    if not content or len(content) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty."
        )

    file_sha256 = hashlib.sha256(content).hexdigest()
    mime_type = file.content_type or "application/octet-stream"

    # Virus / security scan
    is_clean, scan_msg = virus_scanner.scan_file_metadata(
        file_sha256=file_sha256,
        mime_type=mime_type,
        size_bytes=len(content)
    )
    if not is_clean:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Security scan failed: {scan_msg}"
        )

    # Run AI OCR on uploaded bytes
    ocr_result = ocr_engine.extract_from_bytes(document_type, content, filename=file.filename)

    extracted_dict = {}
    for k, v in ocr_result.fields.items():
        extracted_dict[k] = v.value

    extracted_pan = extracted_dict.get("document_number")
    extracted_name = extracted_dict.get("full_name")

    # Run Image Forensics
    forensics = forensics_engine.analyze_image_bytes(
        image_bytes=content,
        filename=file.filename,
        expected_doc_type=document_type,
        pan_number=extracted_pan,
        applicant_name=extracted_name
    )

    return OCRScanResponse(
        document_type=document_type.upper(),
        ocr_status="failed" if ocr_result.extraction_failed else "completed",
        extracted_fields=extracted_dict,
        confidence_score=int(ocr_result.overall_confidence * 100),
        model_version=ocr_result.model_version,
        raw_text=ocr_result.raw_text,
        forensics=forensics.model_dump()
    )
