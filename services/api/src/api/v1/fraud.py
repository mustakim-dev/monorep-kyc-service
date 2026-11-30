from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.src.core.database import get_db_session
from services.api.src.core.auth import UserClaims, require_permission
from services.api.src.models.entities import FraudAssessment, FraudRule, ComplianceAlert
from services.api.src.fraud.infrastructure.model_registry import model_registry
from services.api.src.fraud.application.rule_engine import DEFAULT_RULES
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


@router.get(
    "/model/info",
    status_code=status.HTTP_200_OK,
    summary="Get Active ML Fraud Model Metadata",
)
async def get_fraud_model_info(
    claims: UserClaims = Depends(require_permission("applications:read")),
):
    meta = model_registry.get_metadata()
    return {
        "model_version": meta.get("model_version"),
        "selected_algorithm": meta.get("selected_algorithm"),
        "feature_columns": meta.get("feature_columns", []),
        "approved_for_serving": meta.get("approved_for_serving", False),
        "held_out_test_metrics": meta.get("held_out_test_metrics", {}),
        "trained_at_utc": meta.get("trained_at_utc"),
    }


class FraudRuleCreateRequest(BaseModel):
    rule_code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=3, max_length=150)
    rule_type: str = Field(..., pattern="^(VELOCITY|GEO_ANOMALY|DEVICE_FINGERPRINT)$")
    threshold_config: dict
    risk_points: int = Field(default=25, ge=1, le=100)
    is_active: bool = True


class FraudRuleUpdateRequest(BaseModel):
    threshold_config: Optional[dict] = None
    risk_points: Optional[int] = Field(default=None, ge=1, le=100)
    is_active: Optional[bool] = None


@router.get("/rules", status_code=status.HTTP_200_OK, summary="List Configurable Fraud Rules")
async def list_fraud_rules(
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(FraudRule).where(FraudRule.tenant_id == claims.tenant_id).order_by(FraudRule.created_at.asc())
    )
    rules = list(res.scalars().all())
    if not rules:
        for d in DEFAULT_RULES:
            rule = FraudRule(tenant_id=claims.tenant_id, **d)
            session.add(rule)
            rules.append(rule)
        await session.commit()
        for r in rules:
            await session.refresh(r)

    return [
        {
            "id": r.id,
            "rule_code": r.rule_code,
            "name": r.name,
            "rule_type": r.rule_type,
            "threshold_config": r.threshold_config,
            "risk_points": r.risk_points,
            "is_active": r.is_active,
        }
        for r in rules
    ]


@router.post("/rules", status_code=status.HTTP_201_CREATED, summary="Create Configurable Fraud Rule")
async def create_fraud_rule(
    payload: FraudRuleCreateRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    rule = FraudRule(
        tenant_id=claims.tenant_id,
        rule_code=payload.rule_code.strip().upper(),
        name=payload.name.strip(),
        rule_type=payload.rule_type,
        threshold_config=payload.threshold_config,
        risk_points=payload.risk_points,
        is_active=payload.is_active,
    )
    session.add(rule)
    await session.commit()
    await session.refresh(rule)
    return {
        "id": rule.id,
        "rule_code": rule.rule_code,
        "name": rule.name,
        "rule_type": rule.rule_type,
        "threshold_config": rule.threshold_config,
        "risk_points": rule.risk_points,
        "is_active": rule.is_active,
    }


@router.patch("/rules/{rule_id}", status_code=status.HTTP_200_OK, summary="Update Configurable Fraud Rule")
async def update_fraud_rule(
    rule_id: str,
    payload: FraudRuleUpdateRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(FraudRule).where(FraudRule.id == rule_id, FraudRule.tenant_id == claims.tenant_id)
    )
    rule = res.scalar_one_or_none()
    if not rule:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fraud rule not found.")

    if payload.threshold_config is not None:
        rule.threshold_config = payload.threshold_config
    if payload.risk_points is not None:
        rule.risk_points = payload.risk_points
    if payload.is_active is not None:
        rule.is_active = payload.is_active

    await session.commit()
    await session.refresh(rule)
    return {
        "id": rule.id,
        "rule_code": rule.rule_code,
        "name": rule.name,
        "rule_type": rule.rule_type,
        "threshold_config": rule.threshold_config,
        "risk_points": rule.risk_points,
        "is_active": rule.is_active,
    }


class ResolveAlertRequest(BaseModel):
    resolution_notes: str = Field(..., min_length=5, max_length=1000)


@router.get("/alerts", status_code=status.HTTP_200_OK, summary="List Auto-Flagged High-Risk Compliance Alerts")
async def list_compliance_alerts(
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(ComplianceAlert)
        .where(ComplianceAlert.tenant_id == claims.tenant_id)
        .order_by(ComplianceAlert.created_at.desc())
    )
    alerts = list(res.scalars().all())
    return [
        {
            "id": a.id,
            "assessment_id": a.assessment_id,
            "transaction_id": a.transaction_id,
            "severity": a.severity,
            "fraud_score": a.fraud_score,
            "triggered_rules": a.triggered_rules or [],
            "notification_status": a.notification_status,
            "notification_channels": a.notification_channels or [],
            "status": a.status,
            "acknowledged_by": a.acknowledged_by,
            "resolved_by": a.resolved_by,
            "resolution_notes": a.resolution_notes,
            "created_at": a.created_at,
        }
        for a in alerts
    ]


@router.post("/alerts/{alert_id}/acknowledge", status_code=status.HTTP_200_OK, summary="Acknowledge Compliance Alert")
async def acknowledge_compliance_alert(
    alert_id: str,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(ComplianceAlert).where(ComplianceAlert.id == alert_id, ComplianceAlert.tenant_id == claims.tenant_id)
    )
    alert = res.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compliance alert not found.")
    alert.status = "ACKNOWLEDGED"
    alert.acknowledged_by = claims.user_id
    alert.acknowledged_at = datetime.now(timezone.utc)
    await session.commit()
    return {"id": alert.id, "status": alert.status, "acknowledged_by": alert.acknowledged_by}


@router.post("/alerts/{alert_id}/resolve", status_code=status.HTTP_200_OK, summary="Resolve Compliance Alert")
async def resolve_compliance_alert(
    alert_id: str,
    payload: ResolveAlertRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(ComplianceAlert).where(ComplianceAlert.id == alert_id, ComplianceAlert.tenant_id == claims.tenant_id)
    )
    alert = res.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compliance alert not found.")
    alert.status = "RESOLVED"
    alert.resolved_by = claims.user_id
    alert.resolved_at = datetime.now(timezone.utc)
    alert.resolution_notes = payload.resolution_notes.strip()
    await session.commit()
    return {"id": alert.id, "status": alert.status, "resolved_by": alert.resolved_by}
