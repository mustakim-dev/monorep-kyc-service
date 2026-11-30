from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Dict, Any
from services.api.src.fraud.domain.enums import RiskLevel, AssessmentStatus


@dataclass
class FraudAssessmentResult:
    assessment_id: str
    transaction_id: str
    tenant_id: str
    fraud_score: float
    risk_level: RiskLevel
    model_version: str
    status: AssessmentStatus
    risk_factors: List[str] = field(default_factory=list)
    features_used: Dict[str, Any] = field(default_factory=dict)
    latency_ms: float = 0.0
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
