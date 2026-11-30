from datetime import date, timedelta
import pytest

from services.api.src.kyb.enums import (
    DocumentType,
    DocumentPurpose,
    EntityConstitution,
)
from services.api.src.kyb.validators import (
    validate_pan,
    validate_pan_for_constitution,
    validate_gstin,
    validate_pin_code,
    validate_indian_mobile,
    validate_dob,
    is_document_eligible_for_purpose,
)
from services.api.src.kyb.bo_engine import (
    OwnershipEdge,
    BeneficialOwnershipEngine,
)


@pytest.mark.parametrize("pan,expected", [
    ("ABCDE1234F", True),
    ("abcde1234f", True),
    ("ABCD12345F", False),
    ("12345ABCDE", False),
    ("", False),
])
def test_validate_pan_ut001_to_ut003(pan, expected):
    assert validate_pan(pan) is expected


def test_pan_constitution_fourth_char_validation():
    ok_co, _ = validate_pan_for_constitution("AAACC1234F", EntityConstitution.PRIVATE_LIMITED)
    assert ok_co is True

    bad_co, _ = validate_pan_for_constitution("AAAPA1234F", EntityConstitution.PRIVATE_LIMITED)
    assert bad_co is False


def test_validate_gstin_and_embedded_pan_ut004():
    ok, _ = validate_gstin("27AAACC1234F1Z5", expected_pan="AAACC1234F")
    assert ok is True

    # Embedded PAN mismatch
    bad_pan, msg = validate_gstin("27AAACC1234F1Z5", expected_pan="BBBBB9999Z")
    assert bad_pan is False
    assert "Embedded PAN" in msg

    # Invalid format
    bad_fmt, _ = validate_gstin("INVALID_GSTIN")
    assert bad_fmt is False


@pytest.mark.parametrize("pin,expected", [
    ("400001", True),
    ("110001", True),
    ("010001", False),
    ("40001", False),
    ("ABCDEF", False),
])
def test_validate_pin_code_ut005_ut006(pin, expected):
    assert validate_pin_code(pin) is expected


def test_validate_indian_mobile_and_dob_ut007():
    ok_mob, norm = validate_indian_mobile("+91 98765-43210")
    assert ok_mob is True
    assert norm == "9876543210"

    bad_mob, _ = validate_indian_mobile("1234567890")
    assert bad_mob is False

    future_dob = date.today() + timedelta(days=5)
    ok_dob, _ = validate_dob(future_dob)
    assert ok_dob is False


def test_document_purpose_eligibility_matrix():
    # PAN must NEVER be accepted as OVD identity or address proof
    ok_pan_ovd, _ = is_document_eligible_for_purpose(DocumentType.PAN, DocumentPurpose.OVD_ADDRESS)
    assert ok_pan_ovd is False

    ok_pan_id, _ = is_document_eligible_for_purpose(DocumentType.PAN, DocumentPurpose.OVD_IDENTITY)
    assert ok_pan_id is False

    ok_pan_tax, _ = is_document_eligible_for_purpose(DocumentType.PAN, DocumentPurpose.TAX_IDENTIFIER)
    assert ok_pan_tax is True

    ok_pass_ovd, _ = is_document_eligible_for_purpose(DocumentType.PASSPORT, DocumentPurpose.OVD_IDENTITY)
    assert ok_pass_ovd is True


def test_bo_graph_indirect_ownership_and_circular_detection_ut011_to_ut013():
    # Indirect ownership: Person A owns 50% of HoldCo, HoldCo owns 40% of TargetCo => 20% > 10%
    edges = [
        OwnershipEdge(
            owner_id="HOLDCO_1", owner_name="Alpha Holdings Pvt Ltd",
            owner_is_natural_person=False, target_id="TARGET_CO", ownership_percentage=40.0
        ),
        OwnershipEdge(
            owner_id="PERSON_A", owner_name="Ananya Verma",
            owner_is_natural_person=True, target_id="HOLDCO_1", ownership_percentage=50.0
        ),
    ]
    res = BeneficialOwnershipEngine.evaluate_ownership_graph(
        entity_id="TARGET_CO",
        constitution=EntityConstitution.PRIVATE_LIMITED,
        edges=edges,
    )
    assert res.circular_ownership_detected is False
    assert res.requires_manual_review is False
    assert "PERSON_A" in res.identified_natural_person_bos
    assert res.identified_natural_person_bos["PERSON_A"]["effective_ownership_pct"] == 20.0

    # Circular ownership: TARGET_CO <- HOLDCO_A <- HOLDCO_B <- HOLDCO_A
    circ_edges = [
        OwnershipEdge(owner_id="HOLDCO_A", owner_name="A", owner_is_natural_person=False, target_id="TARGET_CO", ownership_percentage=50.0),
        OwnershipEdge(owner_id="HOLDCO_B", owner_name="B", owner_is_natural_person=False, target_id="HOLDCO_A", ownership_percentage=50.0),
        OwnershipEdge(owner_id="HOLDCO_A", owner_name="A", owner_is_natural_person=False, target_id="HOLDCO_B", ownership_percentage=50.0),
    ]
    circ_res = BeneficialOwnershipEngine.evaluate_ownership_graph(
        entity_id="TARGET_CO",
        constitution=EntityConstitution.PRIVATE_LIMITED,
        edges=circ_edges,
    )
    assert circ_res.circular_ownership_detected is True
    assert circ_res.requires_manual_review is True
