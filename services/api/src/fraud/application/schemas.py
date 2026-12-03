import math
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, field_validator
from services.api.src.fraud.domain.enums import RiskLevel


class FraudScoreRequest(BaseModel):
    transaction_id: str = Field(..., min_length=1, max_length=128, description="Unique transaction identifier")
    amount: float = Field(..., gt=0, description="Transaction monetary amount (must be > 0)")
    transaction_hour: int = Field(..., ge=0, le=23, description="Hour of day (0-23)")
    transaction_frequency: int = Field(..., ge=0, description="Recent transaction count in sliding window")
    is_new_device: bool = Field(..., description="Whether transaction originates from an unrecognized device")
    is_new_location: bool = Field(..., description="Whether transaction originates from a new location/IP")

    # Optional enrichment fields
    avg_transaction_amount: Optional[float] = Field(
        default=None, gt=0, description="Customer historical average transaction amount"
    )
    account_age_days: Optional[int] = Field(
        default=30, ge=0, description="Age of customer account in days"
    )
    failed_attempts: Optional[int] = Field(
        default=0, ge=0, description="Recent failed authentication/PIN attempts"
    )
    transaction_type: Optional[str] = Field(
        default="TRANSFER", description="Payment channel or type (TRANSFER, UPI, CARD, CASH_OUT)"
    )
    device_fingerprint: Optional[str] = Field(
        default=None, max_length=128, description="Device fingerprint hash for rule engine checks"
    )
    geo_country: Optional[str] = Field(
        default="IN", max_length=8, description="ISO-2 country code of transaction origin"
    )

    @field_validator("transaction_id")
    @classmethod
    def validate_transaction_id(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("transaction_id must not be blank or whitespace only.")
        return clean

    @field_validator("amount", "avg_transaction_amount")
    @classmethod
    def validate_finite_amount(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and not math.isfinite(v):
            raise ValueError("Numerical amount must be finite (no NaN or Infinity).")
        return v


class FraudScoreResponse(BaseModel):
    transaction_id: str
    fraud_score: float = Field(..., ge=0.0, le=1.0, description="Estimated probability of fraud [0.0, 1.0]")
    fraud_probability: float = Field(0.0, ge=0.0, le=1.0, description="Alias of fraud_score for Sprint 3 contract")
    risk_score: int = Field(0, ge=0, le=100, description="Integer risk score 0-100")
    risk_level: RiskLevel
    decision_outcome: str = Field("APPROVE", description="APPROVE | REVIEW | DECLINE")
    policy_version: str = Field("default", description="Active tenant FraudPolicyVersion used for decisioning")
    prediction: str = Field("LEGITIMATE", description="FRAUDULENT | LEGITIMATE")
    model_version: str
    assessment_id: Optional[str] = None
    risk_factors: List[str] = Field(default_factory=list)
    triggered_rules: List[str] = Field(default_factory=list)
    rule_risk_points: int = 0
    compliance_alert_id: Optional[str] = None
    compliance_notified: bool = False


class FraudAssessmentHistoryItem(BaseModel):
    id: str
    transaction_id: str
    fraud_score: float
    risk_level: str
    model_version: str
    status: str
    risk_factors: Optional[List[str]] = None
    latency_ms: Optional[float] = None
