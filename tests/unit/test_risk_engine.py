import pytest
from services.api.src.core.risk_engine import risk_engine

def test_risk_engine_clean_applicant_low_risk():
    report = risk_engine.assess(
        application_id="app-clean-01",
        tenant_id="tenant-1",
        validation_status="PASSED",
        provider_verified=True,
        is_pep_or_sanctioned=False,
        submission_velocity_count=1
    )
    assert report.total_risk_score == 0
    assert report.risk_tier == "LOW"
    assert report.recommendation == "AUTO_APPROVE_ELIGIBLE"
    assert any(s.rule_id == "RSK-DOC-000" and not s.triggered for s in report.signals)

def test_risk_engine_unverified_and_flagged_medium_risk():
    report = risk_engine.assess(
        application_id="app-med-01",
        tenant_id="tenant-1",
        validation_status="FLAGGED",
        provider_verified=False,
        is_pep_or_sanctioned=False,
        submission_velocity_count=1
    )
    # FLAGGED (20) + Unverified (30) = 50 -> MEDIUM
    assert report.total_risk_score == 50
    assert report.risk_tier == "MEDIUM"
    assert report.recommendation == "MANUAL_REVIEW"

def test_risk_engine_sanctions_hit_high_risk():
    report = risk_engine.assess(
        application_id="app-sanction-01",
        tenant_id="tenant-1",
        validation_status="PASSED",
        provider_verified=True,
        is_pep_or_sanctioned=True,
        submission_velocity_count=1
    )
    # Sanctions (45) -> Medium/High
    assert report.total_risk_score == 45
    assert any(s.rule_id == "RSK-CMP-001" and s.triggered for s in report.signals)

def test_risk_engine_failed_document_and_sanctions_caps_at_100():
    report = risk_engine.assess(
        application_id="app-worst-01",
        tenant_id="tenant-1",
        validation_status="FAILED", # 40
        provider_verified=False,    # 30
        is_pep_or_sanctioned=True,  # 45
        submission_velocity_count=5 # 15
    )
    # 40 + 30 + 45 + 15 = 130 -> Capped at 100
    assert report.total_risk_score == 100
    assert report.risk_tier == "HIGH"
    assert report.recommendation == "ESCALATE_TO_COMPLIANCE"
