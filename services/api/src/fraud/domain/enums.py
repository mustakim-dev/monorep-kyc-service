from enum import Enum


class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class AssessmentStatus(str, Enum):
    COMPLETED = "COMPLETED"
    FALLBACK_USED = "FALLBACK_USED"
    FAILED = "FAILED"
