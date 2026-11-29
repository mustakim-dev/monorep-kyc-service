import re
import io
from typing import Dict, Any, List, Optional, Tuple
from pydantic import BaseModel, Field
from PIL import Image

class ForensicsFlag(BaseModel):
    code: str
    severity: str # "CRITICAL" | "HIGH" | "MEDIUM" | "INFO"
    message: str

class ForensicsReport(BaseModel):
    is_tampered: bool
    tamper_score: int = Field(ge=0, le=100) # 0 = pristine, 100 = altered
    verdict: str # "CLEAN" | "SUSPICIOUS" | "TAMPERED"
    flags: List[ForensicsFlag] = Field(default_factory=list)
    image_metadata: Dict[str, Any] = Field(default_factory=dict)
    pan_syntax_valid: Optional[bool] = None
    surname_match: Optional[bool] = None

class DocumentForensicsEngine:
    """
    Forensics & Tamper Detection Engine.
    Detects digital manipulation, Photoshop/editing software signatures,
    metadata tampering, physical geometry anomalies, and PAN structural checks.
    """
    EDITING_SOFTWARE_SIGNATURES = [
        "photoshop", "adobe photoshop", "gimp", "canva", "picsart",
        "photopea", "pixelmator", "paint.net", "coreldraw", "snapseed",
        "vsco", "pixlr", "fotor", "lightroom", "affinity"
    ]

    PAN_REGEX = re.compile(r'^[A-Z]{5}[0-9]{4}[A-Z]$')
    VALID_ENTITY_TYPES = {
        'P': 'Individual',
        'C': 'Company',
        'H': 'Hindu Undivided Family (HUF)',
        'F': 'Firm / Partnership',
        'A': 'Association of Persons (AOP)',
        'T': 'Trust',
        'B': 'Body of Individuals (BOI)',
        'L': 'Local Authority',
        'J': 'Artificial Juridical Person',
        'G': 'Government Agency'
    }

    @classmethod
    def analyze_image_bytes(
        cls,
        image_bytes: bytes,
        filename: Optional[str] = None,
        expected_doc_type: str = "PAN",
        pan_number: Optional[str] = None,
        applicant_name: Optional[str] = None
    ) -> ForensicsReport:
        flags: List[ForensicsFlag] = []
        metadata: Dict[str, Any] = {
            "size_bytes": len(image_bytes),
            "filename": filename or "unknown"
        }
        tamper_points = 0

        # 1. Byte-level & String signature scan for editing software
        lower_bytes = image_bytes.lower()
        detected_software = []
        for sig in cls.EDITING_SOFTWARE_SIGNATURES:
            sig_bytes = sig.encode("utf-8")
            if sig_bytes in lower_bytes:
                detected_software.append(sig)

        # 2. PDF & PIL Image Inspection
        is_pdf = image_bytes.startswith(b"%PDF") or (filename and filename.lower().endswith(".pdf"))
        if is_pdf:
            try:
                import pypdfium2
                pdf = pypdfium2.PdfDocument(image_bytes)
                if len(pdf) > 0:
                    page = pdf[0]
                    width, height = page.get_size()
                    ratio = round(width / max(height, 1), 3)
                    metadata.update({
                        "width": int(width),
                        "height": int(height),
                        "format": "PDF",
                        "mode": "Document/Scanned Page",
                        "aspect_ratio": ratio
                    })
            except Exception as e:
                metadata["pdf_note"] = str(e)
        else:
            try:
                with Image.open(io.BytesIO(image_bytes)) as img:
                    width, height = img.size
                    img_format = img.format or "UNKNOWN"
                    mode = img.mode
                    ratio = round(width / max(height, 1), 3)

                    metadata.update({
                        "width": width,
                        "height": height,
                        "format": img_format,
                        "mode": mode,
                        "aspect_ratio": ratio
                    })

                    # Check EXIF Software tag (0x0131)
                    exif = img.getexif()
                    if exif:
                        software_tag = exif.get(0x0131)
                        if software_tag:
                            metadata["exif_software"] = str(software_tag)
                            tag_lower = str(software_tag).lower()
                            for sig in cls.EDITING_SOFTWARE_SIGNATURES:
                                if sig in tag_lower and sig not in detected_software:
                                    detected_software.append(sig)

                    # Check info dictionary
                    for k, v in img.info.items():
                        if isinstance(v, str):
                            v_lower = v.lower()
                            for sig in cls.EDITING_SOFTWARE_SIGNATURES:
                                if sig in v_lower and sig not in detected_software:
                                    detected_software.append(sig)

                    # Aspect ratio verification for ID cards (ISO/IEC 7810 ID-1: ratio ≈ 1.586)
                    if expected_doc_type.upper() in ["PAN", "AADHAAR", "DRIVING_LICENSE"]:
                        if ratio < 1.1 or ratio > 2.2:
                            flags.append(ForensicsFlag(
                                code="FORENSIC_ANOMALOUS_ASPECT_RATIO",
                                severity="MEDIUM",
                                message=f"Image aspect ratio {ratio:.2f} deviates significantly from standard ID card ratio (1.58 - 1.60)."
                            ))
                            tamper_points += 15

                    # Resolution check
                    if width < 400 or height < 250:
                        flags.append(ForensicsFlag(
                            code="FORENSIC_LOW_RESOLUTION",
                            severity="MEDIUM",
                            message=f"Image resolution ({width}x{height}) is below recommended OCR threshold (minimum 600x380 px)."
                        ))
                        tamper_points += 10

            except Exception as e:
                metadata["parse_note"] = f"Non-image or custom stream: {str(e)}"

        # Evaluate detected editing software
        if detected_software:
            tamper_points += 60
            software_str = ", ".join(set(detected_software)).title()
            metadata["detected_editing_software"] = software_str
            flags.append(ForensicsFlag(
                code="FORENSIC_EDITING_SOFTWARE_DETECTED",
                severity="CRITICAL",
                message=f"Digital photo manipulation tool signature detected in file metadata: {software_str}. Possible edited or fabricated document."
            ))

        # 3. PAN Structural & Algorithmic Checksum
        pan_syntax_valid = None
        surname_match = None
        doc_type_upper = (expected_doc_type or "PAN").upper()
        if pan_number:
            id_clean = pan_number.strip().upper()
            if doc_type_upper in ["AADHAAR", "ADHAAR"]:
                digits_only = id_clean.replace(" ", "")
                if re.match(r'^[2-9]\d{11}$', digits_only):
                    pan_syntax_valid = True
                    metadata["id_entity_type"] = "Aadhaar (12-digit UIDAI Standard)"
                else:
                    pan_syntax_valid = False
                    flags.append(ForensicsFlag(
                        code="FORENSIC_INVALID_AADHAAR_FORMAT",
                        severity="HIGH",
                        message=f"Aadhaar '{pan_number}' does not match official 12-digit UIDAI format."
                    ))
                    tamper_points += 30
            elif doc_type_upper == "PAN":
                if cls.PAN_REGEX.match(id_clean):
                    pan_syntax_valid = True
                    entity_char = id_clean[3]
                    entity_desc = cls.VALID_ENTITY_TYPES.get(entity_char, "Unknown")
                    metadata["pan_entity_type"] = f"{entity_char} ({entity_desc})"

                    # 5th character: must match first letter of surname if applicant name is provided
                    if applicant_name:
                        name_parts = applicant_name.strip().split()
                        if name_parts:
                            surname = name_parts[-1].upper()
                            if surname:
                                expected_char = surname[0]
                                actual_char = id_clean[4]
                                if actual_char == expected_char:
                                    surname_match = True
                                else:
                                    surname_match = False
                                    flags.append(ForensicsFlag(
                                        code="FORENSIC_PAN_SURNAME_MISMATCH",
                                        severity="HIGH",
                                        message=f"5th character of PAN '{actual_char}' does not match applicant surname '{surname}' (expected '{expected_char}')."
                                    ))
                                    tamper_points += 35
                else:
                    pan_syntax_valid = False
                    flags.append(ForensicsFlag(
                        code="FORENSIC_INVALID_PAN_FORMAT",
                        severity="CRITICAL",
                        message=f"PAN '{id_clean}' does not match official Income Tax Department 10-digit format."
                    ))
                    tamper_points += 40

        total_tamper_score = min(100, tamper_points)
        if total_tamper_score >= 50:
            verdict = "TAMPERED"
            is_tampered = True
        elif total_tamper_score >= 20:
            verdict = "SUSPICIOUS"
            is_tampered = False
        else:
            verdict = "CLEAN"
            is_tampered = False

        return ForensicsReport(
            is_tampered=is_tampered,
            tamper_score=total_tamper_score,
            verdict=verdict,
            flags=flags,
            image_metadata=metadata,
            pan_syntax_valid=pan_syntax_valid,
            surname_match=surname_match
        )

forensics_engine = DocumentForensicsEngine()
