import re
from datetime import date
from typing import Dict, Set, Optional, Tuple
from services.api.src.kyb.enums import DocumentType, DocumentPurpose, EntityConstitution

PAN_PATTERN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
PIN_PATTERN = re.compile(r"^[1-9][0-9]{5}$")
MOBILE_PATTERN = re.compile(r"^[6-9][0-9]{9}$")

# RBI OVD & Document-Purpose Eligibility Matrix
# Critical rule: PAN and Form 60 are tax identifiers; NEVER accepted as OVD identity/address proof.
DOCUMENT_PURPOSE_MATRIX: Dict[DocumentPurpose, Set[DocumentType]] = {
    DocumentPurpose.OVD_IDENTITY: {
        DocumentType.PASSPORT,
        DocumentType.DRIVING_LICENSE,
        DocumentType.AADHAAR,
        DocumentType.VOTER_ID,
        DocumentType.NREGA_JOB_CARD,
        DocumentType.NPR_LETTER,
    },
    DocumentPurpose.OVD_ADDRESS: {
        DocumentType.PASSPORT,
        DocumentType.DRIVING_LICENSE,
        DocumentType.AADHAAR,
        DocumentType.VOTER_ID,
        DocumentType.NREGA_JOB_CARD,
        DocumentType.NPR_LETTER,
    },
    DocumentPurpose.TAX_IDENTIFIER: {
        DocumentType.PAN,
        DocumentType.FORM_60,
    },
    DocumentPurpose.BUSINESS_EXISTENCE: {
        DocumentType.INCORPORATION_CERTIFICATE,
        DocumentType.PARTNERSHIP_DEED,
        DocumentType.TRUST_DEED,
        DocumentType.GST_CERTIFICATE,
        DocumentType.UDYAM_CERTIFICATE,
        DocumentType.OTHER_AUTHORISED_DOCUMENT,
    },
    DocumentPurpose.BUSINESS_ACTIVITY: {
        DocumentType.GST_CERTIFICATE,
        DocumentType.UDYAM_CERTIFICATE,
        DocumentType.OTHER_AUTHORISED_DOCUMENT,
    },
}

# PAN 4th character mapping to entity constitution
CONSTITUTION_PAN_CHAR_MAP: Dict[EntityConstitution, Set[str]] = {
    EntityConstitution.SOLE_PROPRIETORSHIP: {"P"},
    EntityConstitution.PARTNERSHIP: {"F"},
    EntityConstitution.LLP: {"F"},
    EntityConstitution.PRIVATE_LIMITED: {"C"},
    EntityConstitution.PUBLIC_LIMITED: {"C"},
    EntityConstitution.SECTION_8_COMPANY: {"C"},
    EntityConstitution.TRUST: {"T"},
    EntityConstitution.HUF: {"H"},
    EntityConstitution.ASSOCIATION_OF_PERSONS: {"A"},
    EntityConstitution.BODY_OF_INDIVIDUALS: {"B"},
    EntityConstitution.SOCIETY: {"A", "T"},
    EntityConstitution.OTHER_JURIDICAL_PERSON: {"J", "A", "C", "T"},
}


def validate_pan(pan: str) -> bool:
    if not pan:
        return False
    return bool(PAN_PATTERN.fullmatch(pan.strip().upper()))


def validate_pan_for_constitution(pan: str, constitution: EntityConstitution) -> Tuple[bool, str]:
    clean = pan.strip().upper()
    if not validate_pan(clean):
        return False, "Invalid PAN syntax. Expected format: [A-Z]{5}[0-9]{4}[A-Z]."
    allowed_chars = CONSTITUTION_PAN_CHAR_MAP.get(constitution, set())
    if allowed_chars and clean[3] not in allowed_chars:
        return False, (
            f"PAN 4th character '{clean[3]}' does not match constitution '{constitution.value}' "
            f"(expected one of {sorted(allowed_chars)})."
        )
    return True, "Valid PAN for entity constitution."


def validate_gstin(gstin: str, expected_pan: Optional[str] = None) -> Tuple[bool, str]:
    if not gstin:
        return False, "GSTIN is empty."
    clean = gstin.strip().upper()
    if not GSTIN_PATTERN.fullmatch(clean):
        return False, "Invalid GSTIN format. Expected 15-character Indian GSTIN."
    state_code = int(clean[:2])
    if not (1 <= state_code <= 38):
        return False, f"Invalid GSTIN state code '{clean[:2]}'."
    embedded_pan = clean[2:12]
    if expected_pan and embedded_pan != expected_pan.strip().upper():
        return False, f"Embedded PAN '{embedded_pan}' in GSTIN does not match entity PAN."
    return True, "Valid GSTIN."


def validate_pin_code(pin: str) -> bool:
    if not pin:
        return False
    return bool(PIN_PATTERN.fullmatch(pin.strip()))


def validate_indian_mobile(mobile: str) -> Tuple[bool, str]:
    if not mobile:
        return False, ""
    digits = re.sub(r"[\s\-\+]", "", mobile)
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    if not MOBILE_PATTERN.fullmatch(digits):
        return False, ""
    return True, digits


def validate_dob(dob: date, today: Optional[date] = None) -> Tuple[bool, str]:
    ref_today = today or date.today()
    if dob > ref_today:
        return False, "Date of birth cannot be in the future."
    return True, "Valid date of birth."


def is_document_eligible_for_purpose(doc_type: DocumentType, purpose: DocumentPurpose) -> Tuple[bool, str]:
    allowed = DOCUMENT_PURPOSE_MATRIX.get(purpose, set())
    if doc_type not in allowed:
        return False, (
            f"Document type '{doc_type.value}' is not permitted for purpose '{purpose.value}'. "
            f"Allowed types: {sorted(d.value for d in allowed)}."
        )
    return True, "Document eligible for stated purpose."
