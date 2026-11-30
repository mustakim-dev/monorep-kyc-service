from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.src.core.database import get_db_session
from services.api.src.core.auth import UserClaims, require_permission
from services.api.src.models.entities import FraudAssessment
from services.api.src.fraud.application.schemas import (
    FraudScoreRequest,
    FraudScoreResponse,
    FraudAssessmentHistoryItem,
)
from services.api.src.fraud.application.service import FraudPredictionService
from services.api.src.fraud.infrastructure.repository import FraudAssessmentRepository
from services.api.src.fraud.domain.exceptions import (
    FraudDomainError,
    ModelNotLoadedError,
    CorruptModelArtifactError,
    InvalidTransactionDataError,
    PredictionFailedError,
    FraudPersistenceError,
)

router = APIRouter(prefix="/fraud", tags=["AI Transaction Fraud Detection"])


def get_fraud_service(
    session: AsyncSession = Depends(get_db_session),
) -> FraudPredictionService:
    repo = FraudAssessmentRepository(session)
    return FraudPredictionService(repository=repo)


@router.post(
    "/score",
    response_model=FraudScoreResponse,
    status_code=status.HTTP_200_OK,
    summary="Score Transaction Fraud Risk",
    description=(
        "Evaluates transaction features using the versioned ML fraud model and returns an estimated "
        "fraud probability [0.0, 1.0], risk level (LOW/MEDIUM/HIGH), model version, and risk factors. "
        "Note: Fraud score represents estimated fraud probability, not proof of fraud."
    ),
)
async def score_transaction_fraud(
    request: FraudScoreRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    fraud_service: FraudPredictionService = Depends(get_fraud_service),
):
    try:
        return await fraud_service.score_transaction(
            request=request,
            tenant_id=claims.tenant_id,
        )
    except InvalidTransactionDataError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e),
        )
    except (ModelNotLoadedError, CorruptModelArtifactError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Fraud scoring model is currently unavailable. Please try again later.",
        )
    except FraudPersistenceError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database temporarily unavailable for fraud assessment persistence.",
        )
    except (PredictionFailedError, FraudDomainError):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Fraud prediction failed during inference.",
        )


@router.get(
    "/assessments/{transaction_id}",
    response_model=List[FraudAssessmentHistoryItem],
    status_code=status.HTTP_200_OK,
    summary="Get Fraud Assessment History",
    description="Retrieve historical fraud scoring assessments for a given transaction ID within the tenant boundary.",
)
async def get_transaction_assessments(
    transaction_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    if not transaction_id.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="transaction_id must not be blank.",
        )
    repo = FraudAssessmentRepository(session)
    try:
        records = await repo.get_by_transaction_id(
            tenant_id=claims.tenant_id,
            transaction_id=transaction_id.strip(),
        )
    except FraudPersistenceError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database temporarily unavailable while retrieving fraud assessments.",
        )
    return [
        FraudAssessmentHistoryItem(
            id=r.id,
            transaction_id=r.transaction_id,
            fraud_score=r.fraud_score,
            risk_level=r.risk_level,
            model_version=r.model_version,
            status=r.status,
            risk_factors=r.risk_factors,
            latency_ms=r.latency_ms,
        )
        for r in records
    ]


class FraudFeedbackRequest(BaseModel):
    analyst_label: str = Field(..., pattern="^(TRUE_POSITIVE|FALSE_POSITIVE|UNCERTAIN)$")
    notes: str = Field(..., min_length=5, max_length=1000)


@router.post(
    "/assessments/{assessment_id}/feedback",
    status_code=status.HTTP_200_OK,
    summary="Submit Analyst Fraud Feedback",
    description="Record human analyst True/False Positive disposition on a fraud assessment for FPR/FNR tracking and model recalibration.",
)
async def submit_fraud_feedback(
    assessment_id: str,
    payload: FraudFeedbackRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = select(FraudAssessment).where(
        FraudAssessment.id == assessment_id,
        FraudAssessment.tenant_id == claims.tenant_id,
    )
    res = await session.execute(stmt)
    assessment = res.scalar_one_or_none()
    if not assessment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fraud assessment not found for tenant.")

    assessment.analyst_label = payload.analyst_label
    assessment.analyst_feedback_notes = payload.notes.strip()
    assessment.feedback_by = claims.user_id
    assessment.feedback_at = datetime.now(timezone.utc)
    await session.commit()

    return {
        "assessment_id": assessment.id,
        "analyst_label": assessment.analyst_label,
        "feedback_by": assessment.feedback_by,
        "feedback_at": assessment.feedback_at,
    }


@router.get(
    "/metrics/drift",
    status_code=status.HTTP_200_OK,
    summary="Fraud Model Drift & Feedback Summary",
    description="Computes tenant score distribution, high-risk rate drift vs baseline (2%), and analyst True/False Positive counts.",
)
async def get_fraud_drift_metrics(
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = select(FraudAssessment).where(FraudAssessment.tenant_id == claims.tenant_id)
    res = await session.execute(stmt)
    rows = list(res.scalars().all())

    total = len(rows)
    if total == 0:
        return {
            "total_assessments": 0,
            "high_risk_rate": 0.0,
            "baseline_fraud_rate": 0.02,
            "drift_alert": False,
            "feedback_counts": {"TRUE_POSITIVE": 0, "FALSE_POSITIVE": 0, "UNCERTAIN": 0},
        }

    high_count = sum(1 for r in rows if r.risk_level == "HIGH")
    high_rate = round(high_count / total, 4)
    feedback_counts = {
        "TRUE_POSITIVE": sum(1 for r in rows if r.analyst_label == "TRUE_POSITIVE"),
        "FALSE_POSITIVE": sum(1 for r in rows if r.analyst_label == "FALSE_POSITIVE"),
        "UNCERTAIN": sum(1 for r in rows if r.analyst_label == "UNCERTAIN"),
    }
    return {
        "total_assessments": total,
        "high_risk_count": high_count,
        "high_risk_rate": high_rate,
        "baseline_fraud_rate": 0.02,
        "drift_alert": total >= 20 and abs(high_rate - 0.02) > 0.10,
        "feedback_counts": feedback_counts,
    }
