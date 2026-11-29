from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

class RiskSignal(BaseModel):
    rule_id: str
    rule_name: str
    category: str # "IDENTITY" | "DOCUMENT" | "BEHAVIORAL" | "COMPLIANCE"
    score_impact: int
    triggered: bool
    explanation: str

class RiskAssessmentReport(BaseModel):
    application_id: str
    tenant_id: str
    total_risk_score: int # 0 to 100
    risk_tier: str # "LOW" | "MEDIUM" | "HIGH"
    policy_version: str
    recommendation: str # "AUTO_APPROVE_ELIGIBLE" | "MANUAL_REVIEW" | "ESCALATE_TO_COMPLIANCE"
    signals: List[RiskSignal] = Field(default_factory=list)

class RiskEngine:
    """
    Explainable Risk Scoring Pipeline.
    Calculates deterministic risk scores based on multi-source signals.
    """
    def __init__(self, policy_version: str = "v1.0"):
        self.policy_version = policy_version

    def assess(
        self,
        application_id: str,
        tenant_id: str,
        validation_status: str, # "PASSED" | "FLAGGED" | "FAILED"
        provider_verified: bool,
        is_pep_or_sanctioned: bool = False,
        submission_velocity_count: int = 1,
        tamper_detected: bool = False
    ) -> RiskAssessmentReport:
        signals: List[RiskSignal] = []
        score = 0

        # Signal 1: Document Authenticity & Validation
        if validation_status == "FAILED":
            signals.append(RiskSignal(
                rule_id="RSK-DOC-001",
                rule_name="Critical Document Validation Mismatch",
                category="DOCUMENT",
                score_impact=40,
                triggered=True,
                explanation="Document validation detected severe field mismatch or tampered attributes."
            ))
            score += 40
        elif validation_status == "FLAGGED":
            signals.append(RiskSignal(
                rule_id="RSK-DOC-002",
                rule_name="Document Flagged for Quality/Name Discrepancy",
                category="DOCUMENT",
                score_impact=20,
                triggered=True,
                explanation="Minor name or quality discrepancy flagged during OCR validation."
            ))
            score += 20
        else:
            signals.append(RiskSignal(
                rule_id="RSK-DOC-000",
                rule_name="Document Validation Clean",
                category="DOCUMENT",
                score_impact=0,
                triggered=False,
                explanation="All document attributes matched form data cleanly."
            ))

        # Signal 1b: Digital Document Manipulation & Tampering
        if tamper_detected:
            signals.append(RiskSignal(
                rule_id="RSK-DOC-003",
                rule_name="Digital Document Tampering / Manipulation Detected",
                category="DOCUMENT",
                score_impact=50,
                triggered=True,
                explanation="Digital forensics identified photo manipulation software or anomalous metadata indicative of document fabrication."
            ))
            score += 50

        # Signal 2: External Authority Verification
        if not provider_verified:
            signals.append(RiskSignal(
                rule_id="RSK-PRV-001",
                rule_name="External Authority Verification Unsuccessful",
                category="IDENTITY",
                score_impact=30,
                triggered=True,
                explanation="Identity failed official database verification with government registry."
            ))
            score += 30
        else:
            signals.append(RiskSignal(
                rule_id="RSK-PRV-000",
                rule_name="External Authority Verification Verified",
                category="IDENTITY",
                score_impact=0,
                triggered=False,
                explanation="Identity record verified with tax / national identity authority."
            ))

        # Signal 3: Sanctions & PEP (Politically Exposed Person)
        if is_pep_or_sanctioned:
            signals.append(RiskSignal(
                rule_id="RSK-CMP-001",
                rule_name="Sanctions or PEP Match Detected",
                category="COMPLIANCE",
                score_impact=45,
                triggered=True,
                explanation="Applicant name matched international sanctions watchlist or PEP registry."
            ))
            score += 45

        # Signal 4: Velocity Anomaly
        if submission_velocity_count > 3:
            signals.append(RiskSignal(
                rule_id="RSK-BHV-001",
                rule_name="High Velocity Submissions Detected",
                category="BEHAVIORAL",
                score_impact=15,
                triggered=True,
                explanation=f"Applicant submitted {submission_velocity_count} applications in short interval."
            ))
            score += 15

        total_score = min(100, score)

        # Risk Tier & Recommendation Assignment
        if total_score >= 60:
            tier = "HIGH"
            recommendation = "ESCALATE_TO_COMPLIANCE"
        elif total_score >= 25:
            tier = "MEDIUM"
            recommendation = "MANUAL_REVIEW"
        else:
            tier = "LOW"
            recommendation = "AUTO_APPROVE_ELIGIBLE"

        return RiskAssessmentReport(
            application_id=application_id,
            tenant_id=tenant_id,
            total_risk_score=total_score,
            risk_tier=tier,
            policy_version=self.policy_version,
            recommendation=recommendation,
            signals=signals
        )

risk_engine = RiskEngine()
