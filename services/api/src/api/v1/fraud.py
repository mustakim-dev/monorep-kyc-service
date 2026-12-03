import asyncio
import hashlib
import json
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.src.core.database import get_db_session
from services.api.src.core.auth import UserClaims, require_permission
from services.api.src.core.security import encryptor
from services.api.src.core.webhooks import validate_webhook_url
from services.api.src.core.notification_dispatcher import dispatch_compliance_webhooks
from services.api.src.models.entities import (
    FraudAssessment,
    FraudCase,
    FraudDecisionReason,
    FraudFeedback,
    FraudIdempotencyRecord,
    FraudModelDeployment,
    FraudOutboxEvent,
    FraudPolicyVersion,
    FraudRule,
    FraudRuleVersion,
    ComplianceAlert,
    TransactionEvent,
    TransactionFeature,
    WebhookEndpoint,
    WebhookDelivery,
)
from services.api.src.fraud.infrastructure.model_registry import model_registry
from services.api.src.fraud.infrastructure.feature_engine import redis_feature_engine
from ml.training.auto_train import load_auto_train_history, run_auto_training_with_registry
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

_POLICY_CACHE_TTL_SEC = 10.0
_MAX_POLICY_CACHE_SIZE = 1024
_policy_cache: Dict[str, Tuple[float, Optional[Dict[str, Any]]]] = {}


async def _get_active_policy_cached(session: AsyncSession, tenant_id: str) -> Optional[Dict[str, Any]]:
    now = time.monotonic()
    cached = _policy_cache.get(tenant_id)
    if cached and (now - cached[0]) < _POLICY_CACHE_TTL_SEC:
        return cached[1]
    if len(_policy_cache) >= _MAX_POLICY_CACHE_SIZE:
        expired = [k for k, (ts, _) in _policy_cache.items() if (now - ts) >= _POLICY_CACHE_TTL_SEC]
        for k in expired:
            _policy_cache.pop(k, None)
        if len(_policy_cache) >= _MAX_POLICY_CACHE_SIZE:
            _policy_cache.pop(next(iter(_policy_cache)))
    active_policy = (
        await session.execute(
            select(FraudPolicyVersion)
            .where(FraudPolicyVersion.tenant_id == tenant_id, FraudPolicyVersion.is_active == True)
            .order_by(FraudPolicyVersion.created_at.desc())
        )
    ).scalars().first()
    val = (
        {
            "policy_version": active_policy.policy_version,
            "review_threshold": active_policy.review_threshold,
            "decline_threshold": active_policy.decline_threshold,
        }
        if active_policy
        else None
    )
    _policy_cache[tenant_id] = (now, val)
    return val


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
    http_request: Request,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    claims: UserClaims = Depends(require_permission("applications:read")),
    fraud_service: FraudPredictionService = Depends(get_fraud_service),
    session: AsyncSession = Depends(get_db_session),
):
    canonical_req = json.dumps(request.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    req_hash = hashlib.sha256(canonical_req.encode("utf-8")).hexdigest()

    if idempotency_key:
        idemp_res = await session.execute(
            select(FraudIdempotencyRecord).where(
                FraudIdempotencyRecord.tenant_id == claims.tenant_id,
                FraudIdempotencyRecord.idempotency_key == idempotency_key,
            )
        )
        existing_idemp = idemp_res.scalar_one_or_none()
        if existing_idemp:
            if existing_idemp.request_sha256 != req_hash:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency-Key already used with a different transaction payload.",
                )
            return FraudScoreResponse(**existing_idemp.response_payload)

    try:
        result = await fraud_service.score_transaction(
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

    # Persist durable TransactionEvent, TransactionFeature, DecisionReasons, Outbox, and Idempotency
    tx_ev_res = await session.execute(
        select(TransactionEvent).where(
            TransactionEvent.tenant_id == claims.tenant_id,
            TransactionEvent.transaction_id == request.transaction_id,
        )
    )
    if not tx_ev_res.scalar_one_or_none():
        session.add(
            TransactionEvent(
                tenant_id=claims.tenant_id,
                transaction_id=request.transaction_id,
                device_fingerprint=request.device_fingerprint,
                amount=Decimal(str(request.amount)),
                currency="INR",
                request_sha256=req_hash,
                status="SCORED",
            )
        )

    # Compute atomic rolling velocity & device/IP counters (Redis Lua or PG-rehydrated fallback)
    client_ip = http_request.client.host if http_request.client else "unknown"
    cust_ref = request.device_fingerprint or claims.user_id
    velocity_snapshot = await redis_feature_engine.record_and_get_features(
        session=session,
        tenant_id=claims.tenant_id,
        transaction_id=request.transaction_id,
        customer_ref=cust_ref,
        device_fingerprint=request.device_fingerprint or "unknown",
        ip_address=client_ip,
        amount=float(request.amount),
        failed_attempts=int(request.failed_attempts or 0),
    )
    await redis_feature_engine.sync_postgres_profiles(
        session=session,
        tenant_id=claims.tenant_id,
        customer_ref=cust_ref,
        device_fingerprint=request.device_fingerprint or "unknown",
        snapshot=velocity_snapshot,
    )

    session.add(
        TransactionFeature(
            tenant_id=claims.tenant_id,
            assessment_id=result.assessment_id,
            transaction_id=request.transaction_id,
            feature_schema_version="v1",
            features_json={**request.model_dump(mode="json"), "velocity": velocity_snapshot},
            feature_source=velocity_snapshot.get("feature_source", "REQUEST"),
        )
    )
    active_policy = await _get_active_policy_cached(session, claims.tenant_id)
    review_thr = active_policy["review_threshold"] if active_policy else 0.35
    decline_thr = active_policy["decline_threshold"] if active_policy else 0.70
    result.policy_version = active_policy["policy_version"] if active_policy else "default"

    if result.fraud_score >= decline_thr or result.rule_risk_points >= 70:
        result.decision_outcome = "DECLINE"
    elif result.fraud_score >= review_thr or len(result.triggered_rules or []) > 0:
        result.decision_outcome = "REVIEW"
    else:
        result.decision_outcome = "APPROVE"

    for idx, factor in enumerate(result.risk_factors or []):
        session.add(
            FraudDecisionReason(
                tenant_id=claims.tenant_id,
                assessment_id=result.assessment_id,
                reason_type="ML_FACTOR",
                reason_code=f"FACTOR_{idx + 1}",
                description=factor,
            )
        )
    for idx, rule_hit in enumerate(result.triggered_rules or []):
        session.add(
            FraudDecisionReason(
                tenant_id=claims.tenant_id,
                assessment_id=result.assessment_id,
                reason_type="RULE_HIT",
                reason_code=f"RULE_{idx + 1}",
                description=rule_hit,
            )
        )
    session.add(
        FraudOutboxEvent(
            tenant_id=claims.tenant_id,
            topic="fraud.assessment.scored",
            payload={
                "assessment_id": result.assessment_id,
                "transaction_id": request.transaction_id,
                "risk_level": result.risk_level.value,
                "decision_outcome": result.decision_outcome,
                "policy_version": result.policy_version,
            },
            status="pending_dispatch",
        )
    )
    if result.decision_outcome in ("REVIEW", "DECLINE"):
        case_res = await session.execute(
            select(FraudCase).where(
                FraudCase.tenant_id == claims.tenant_id,
                FraudCase.transaction_id == request.transaction_id,
            )
        )
        if not case_res.scalar_one_or_none():
            session.add(
                FraudCase(
                    tenant_id=claims.tenant_id,
                    assessment_id=result.assessment_id,
                    transaction_id=request.transaction_id,
                    status="OPEN",
                )
            )
    if idempotency_key:
        session.add(
            FraudIdempotencyRecord(
                tenant_id=claims.tenant_id,
                idempotency_key=idempotency_key,
                request_sha256=req_hash,
                response_status=200,
                response_payload=result.model_dump(mode="json"),
            )
        )
    await session.commit()
    return result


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

    verified_map = {
        "TRUE_POSITIVE": "CONFIRMED_FRAUD",
        "FALSE_POSITIVE": "CONFIRMED_LEGIT",
        "UNCERTAIN": "UNCERTAIN",
    }
    session.add(
        FraudFeedback(
            tenant_id=claims.tenant_id,
            assessment_id=assessment.id,
            transaction_id=assessment.transaction_id,
            verified_label=verified_map.get(payload.analyst_label, payload.analyst_label),
            label_source="ANALYST_FEEDBACK",
            labeled_by=claims.user_id,
            notes=payload.notes.strip(),
        )
    )
    await session.commit()

    return {
        "assessment_id": assessment.id,
        "analyst_label": assessment.analyst_label,
        "feedback_by": assessment.feedback_by,
        "feedback_at": assessment.feedback_at,
    }


@router.get("/assessments/{assessment_id}/reasons", status_code=status.HTTP_200_OK, summary="List Decision Reasons for Assessment")
async def get_assessment_reasons(
    assessment_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(FraudDecisionReason)
        .where(
            FraudDecisionReason.assessment_id == assessment_id,
            FraudDecisionReason.tenant_id == claims.tenant_id,
        )
        .order_by(FraudDecisionReason.created_at.asc())
    )
    return [
        {
            "id": r.id,
            "reason_type": r.reason_type,
            "reason_code": r.reason_code,
            "description": r.description,
        }
        for r in res.scalars().all()
    ]


@router.get("/feedback", status_code=status.HTTP_200_OK, summary="List Verified Fraud Feedback Records")
async def list_fraud_feedback(
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(FraudFeedback)
        .where(FraudFeedback.tenant_id == claims.tenant_id)
        .order_by(FraudFeedback.created_at.desc())
    )
    return [
        {
            "id": fb.id,
            "assessment_id": fb.assessment_id,
            "transaction_id": fb.transaction_id,
            "verified_label": fb.verified_label,
            "label_source": fb.label_source,
            "labeled_by": fb.labeled_by,
            "notes": fb.notes,
            "created_at": fb.created_at.isoformat() if fb.created_at else None,
        }
        for fb in res.scalars().all()
    ]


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
    await session.flush()
    session.add(
        FraudRuleVersion(
            tenant_id=claims.tenant_id,
            rule_id=rule.id,
            version=1,
            definition_json={
                "rule_code": rule.rule_code,
                "name": rule.name,
                "rule_type": rule.rule_type,
                "threshold_config": rule.threshold_config,
                "risk_points": rule.risk_points,
                "is_active": rule.is_active,
            },
            created_by=claims.user_id,
        )
    )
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
        "version": 1,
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

    ver_res = await session.execute(
        select(FraudRuleVersion.version)
        .where(FraudRuleVersion.rule_id == rule.id, FraudRuleVersion.tenant_id == claims.tenant_id)
        .order_by(FraudRuleVersion.version.desc())
    )
    latest_ver = ver_res.scalars().first() or 0
    next_ver = latest_ver + 1
    session.add(
        FraudRuleVersion(
            tenant_id=claims.tenant_id,
            rule_id=rule.id,
            version=next_ver,
            definition_json={
                "rule_code": rule.rule_code,
                "name": rule.name,
                "rule_type": rule.rule_type,
                "threshold_config": rule.threshold_config,
                "risk_points": rule.risk_points,
                "is_active": rule.is_active,
            },
            created_by=claims.user_id,
        )
    )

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
        "version": next_ver,
    }


@router.get("/rules/{rule_id}/versions", status_code=status.HTTP_200_OK, summary="List Fraud Rule Version History")
async def list_fraud_rule_versions(
    rule_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(FraudRuleVersion)
        .where(FraudRuleVersion.rule_id == rule_id, FraudRuleVersion.tenant_id == claims.tenant_id)
        .order_by(FraudRuleVersion.version.desc())
    )
    return [
        {
            "id": v.id,
            "rule_id": v.rule_id,
            "version": v.version,
            "definition_json": v.definition_json,
            "created_by": v.created_by,
            "created_at": v.created_at.isoformat() if v.created_at else None,
        }
        for v in res.scalars().all()
    ]


class FraudPolicyCreateRequest(BaseModel):
    policy_version: str = Field(..., min_length=1, max_length=32)
    review_threshold: float = Field(default=0.35, ge=0.0, le=1.0)
    decline_threshold: float = Field(default=0.70, ge=0.0, le=1.0)
    is_active: bool = Field(default=True)


@router.get("/policies", status_code=status.HTTP_200_OK, summary="List Fraud Policy Versions")
async def list_fraud_policies(
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(FraudPolicyVersion)
        .where(FraudPolicyVersion.tenant_id == claims.tenant_id)
        .order_by(FraudPolicyVersion.created_at.desc())
    )
    return [
        {
            "id": p.id,
            "policy_version": p.policy_version,
            "review_threshold": p.review_threshold,
            "decline_threshold": p.decline_threshold,
            "is_active": p.is_active,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        }
        for p in res.scalars().all()
    ]


@router.post("/policies", status_code=status.HTTP_201_CREATED, summary="Create or Activate Fraud Policy Version")
async def create_fraud_policy(
    payload: FraudPolicyCreateRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    if payload.review_threshold > payload.decline_threshold:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="review_threshold must be <= decline_threshold.",
        )
    if payload.is_active:
        prev_res = await session.execute(
            select(FraudPolicyVersion).where(
                FraudPolicyVersion.tenant_id == claims.tenant_id,
                FraudPolicyVersion.is_active == True,
            )
        )
        for prev in prev_res.scalars().all():
            prev.is_active = False

    policy = FraudPolicyVersion(
        tenant_id=claims.tenant_id,
        policy_version=payload.policy_version.strip(),
        review_threshold=payload.review_threshold,
        decline_threshold=payload.decline_threshold,
        is_active=payload.is_active,
    )
    session.add(policy)
    try:
        await session.commit()
    except SQLAlchemyError as e:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Policy version '{payload.policy_version}' could not be saved: {e.__class__.__name__}",
        )
    _policy_cache.pop(claims.tenant_id, None)
    await session.refresh(policy)
    return {
        "id": policy.id,
        "policy_version": policy.policy_version,
        "review_threshold": policy.review_threshold,
        "decline_threshold": policy.decline_threshold,
        "is_active": policy.is_active,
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
            "assigned_to": a.assigned_to,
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


class WebhookCreateRequest(BaseModel):
    url: str = Field(..., min_length=8, max_length=500)
    event_types: List[str] = Field(default_factory=lambda: ["fraud.high_risk.flagged"])
    signing_secret: str = Field(..., min_length=12, max_length=256)


@router.post("/webhooks", status_code=status.HTTP_201_CREATED, summary="Register Compliance Webhook Endpoint")
async def register_compliance_webhook(
    payload: WebhookCreateRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    try:
        safe_url = validate_webhook_url(payload.url)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e))
    ep = WebhookEndpoint(
        tenant_id=claims.tenant_id,
        url=safe_url,
        event_types=payload.event_types,
        encrypted_signing_secret=encryptor.encrypt(payload.signing_secret),
        is_active=True,
    )
    session.add(ep)
    await session.commit()
    await session.refresh(ep)
    return {"id": ep.id, "url": ep.url, "event_types": ep.event_types, "is_active": ep.is_active}


@router.get("/webhooks", status_code=status.HTTP_200_OK, summary="List Compliance Webhook Endpoints")
async def list_compliance_webhooks(
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(WebhookEndpoint).where(WebhookEndpoint.tenant_id == claims.tenant_id)
    )
    return [
        {"id": ep.id, "url": ep.url, "event_types": ep.event_types, "is_active": ep.is_active}
        for ep in res.scalars().all()
    ]


@router.get("/webhooks/deliveries", status_code=status.HTTP_200_OK, summary="List Compliance Webhook Deliveries")
async def list_compliance_webhook_deliveries(
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(WebhookDelivery)
        .where(WebhookDelivery.tenant_id == claims.tenant_id)
        .order_by(WebhookDelivery.created_at.desc())
    )
    return [
        {
            "id": d.id,
            "endpoint_id": d.endpoint_id,
            "event_type": d.event_type,
            "status": d.status,
            "http_status": d.http_status,
            "last_error": d.last_error,
            "created_at": d.created_at,
        }
        for d in res.scalars().all()
    ]


class AlertAssignRequest(BaseModel):
    officer_id: str = Field(..., min_length=2, max_length=64)


class AlertTransitionRequest(BaseModel):
    status: str = Field(..., pattern="^(UNDER_INVESTIGATION|ESCALATED|RESOLVED|FALSE_POSITIVE)$")
    notes: str = Field(..., min_length=5, max_length=1000)


@router.post("/alerts/{alert_id}/assign", status_code=status.HTTP_200_OK, summary="Assign Compliance Case")
async def assign_compliance_alert(
    alert_id: str,
    payload: AlertAssignRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(ComplianceAlert).where(ComplianceAlert.id == alert_id, ComplianceAlert.tenant_id == claims.tenant_id)
    )
    alert = res.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compliance alert not found.")
    alert.assigned_to = payload.officer_id.strip()
    if alert.status == "OPEN":
        alert.status = "UNDER_INVESTIGATION"
    await session.commit()
    return {"id": alert.id, "assigned_to": alert.assigned_to, "status": alert.status}


@router.post("/alerts/{alert_id}/transition", status_code=status.HTTP_200_OK, summary="Transition Compliance Case Status")
async def transition_compliance_alert(
    alert_id: str,
    payload: AlertTransitionRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(ComplianceAlert).where(ComplianceAlert.id == alert_id, ComplianceAlert.tenant_id == claims.tenant_id)
    )
    alert = res.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compliance alert not found.")
    alert.status = payload.status
    alert.resolution_notes = payload.notes.strip()
    if payload.status in ("RESOLVED", "FALSE_POSITIVE"):
        alert.resolved_by = claims.user_id
        alert.resolved_at = datetime.now(timezone.utc)
    await session.commit()
    return {"id": alert.id, "status": alert.status, "resolution_notes": alert.resolution_notes}


class ModelPromoteRequest(BaseModel):
    version: str = Field(..., min_length=1, max_length=32)


@router.post("/model/promote", status_code=status.HTTP_200_OK, summary="Promote Validated Fraud Model Version")
async def promote_fraud_model(
    payload: ModelPromoteRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
):
    try:
        return model_registry.promote_model(payload.version.strip())
    except (ModelNotLoadedError, CorruptModelArtifactError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post("/model/rollback", status_code=status.HTTP_200_OK, summary="Roll Back Fraud Model Version")
async def rollback_fraud_model(
    claims: UserClaims = Depends(require_permission("applications:decide")),
):
    try:
        return model_registry.rollback_model()
    except (ModelNotLoadedError, CorruptModelArtifactError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post("/model/shadow", status_code=status.HTTP_200_OK, summary="Configure Shadow Fraud Model")
async def set_shadow_fraud_model(
    payload: ModelPromoteRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
):
    try:
        return model_registry.set_shadow_model(payload.version.strip())
    except (ModelNotLoadedError, CorruptModelArtifactError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


class AutoTrainRequest(BaseModel):
    min_total_samples: int = Field(default=5000, ge=200, le=50000)
    n_synthetic_samples: int = Field(default=5000, ge=200, le=50000)
    auto_promote: bool = Field(default=True)
    stage_shadow_on_hold: bool = Field(default=True)
    random_state: int = Field(default=42, ge=0)


@router.post("/model/auto-train", status_code=status.HTTP_200_OK, summary="Run Automated Fraud ML Training Pipeline")
async def trigger_auto_train(
    payload: AutoTrainRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = (
        select(FraudAssessment, TransactionFeature)
        .join(TransactionFeature, TransactionFeature.assessment_id == FraudAssessment.id)
        .where(
            FraudAssessment.tenant_id == claims.tenant_id,
            FraudAssessment.analyst_label.in_(["TRUE_POSITIVE", "FALSE_POSITIVE"]),
        )
    )
    res = await session.execute(stmt)
    labeled_records = [
        {
            "features_json": feat.features_json,
            "label": assess.analyst_label,
            "timestamp": assess.created_at,
        }
        for assess, feat in res.all()
    ]

    try:
        summary = await asyncio.to_thread(
            run_auto_training_with_registry,
            model_registry,
            labeled_records,
            None,
            payload.min_total_samples,
            payload.n_synthetic_samples,
            payload.auto_promote,
            payload.stage_shadow_on_hold,
            payload.random_state,
        )
    except (ValueError, RuntimeError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Auto-training validation error: {e}")
    except Exception:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Auto-training execution failed.")

    role = (
        "CHAMPION"
        if summary["action_taken"] == "PROMOTED"
        else "SHADOW"
        if summary["action_taken"] == "STAGED_SHADOW"
        else "CANDIDATE"
    )
    existing_dep = (
        await session.execute(
            select(FraudModelDeployment).where(FraudModelDeployment.model_version == summary["model_version"])
        )
    ).scalar_one_or_none()
    if existing_dep:
        existing_dep.algorithm = summary["selected_algorithm"]
        existing_dep.role = role
        existing_dep.artifact_sha256 = summary["sha256_checksum"]
        existing_dep.deployed_at = datetime.now(timezone.utc)
    else:
        session.add(
            FraudModelDeployment(
                model_version=summary["model_version"],
                algorithm=summary["selected_algorithm"],
                role=role,
                artifact_sha256=summary["sha256_checksum"],
            )
        )
    await session.commit()
    return summary


@router.get("/model/auto-train/status", status_code=status.HTTP_200_OK, summary="Get Auto-Training Pipeline Status & History")
async def get_auto_train_status(
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = select(FraudAssessment.id).where(
        FraudAssessment.tenant_id == claims.tenant_id,
        FraudAssessment.analyst_label.in_(["TRUE_POSITIVE", "FALSE_POSITIVE"]),
    )
    res = await session.execute(stmt)
    labeled_count = len(res.scalars().all())
    return {
        "active_version": model_registry.default_version,
        "shadow_version": model_registry.shadow_version,
        "labeled_feedback_count": labeled_count,
        "recent_runs": load_auto_train_history(model_registry.artifact_base_dir)[:10],
    }


@router.get("/health/live", status_code=status.HTTP_200_OK, summary="Fraud Service Liveness")
async def fraud_health_live():
    return {"status": "alive", "service": "feonk-fraud"}


@router.get("/health/ready", status_code=status.HTTP_200_OK, summary="Fraud Service Readiness")
async def fraud_health_ready(session: AsyncSession = Depends(get_db_session)):
    from sqlalchemy import text
    await session.execute(text("SELECT 1"))
    model_registry.get_model()
    return {"status": "ready", "model_version": model_registry.default_version}


@router.get("/transactions/{transaction_id}/assessments", response_model=List[FraudAssessmentHistoryItem], status_code=status.HTTP_200_OK)
async def get_assessments_for_transaction(
    transaction_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    repo = FraudAssessmentRepository(session)
    return await repo.get_by_transaction_id(transaction_id=transaction_id, tenant_id=claims.tenant_id)


@router.get("/models", status_code=status.HTTP_200_OK, summary="List Fraud Model Deployments")
async def list_fraud_models(
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(select(FraudModelDeployment).order_by(FraudModelDeployment.deployed_at.desc()))
    deployments = [
        {
            "model_version": d.model_version,
            "algorithm": d.algorithm,
            "role": d.role,
            "artifact_sha256": d.artifact_sha256,
        }
        for d in res.scalars().all()
    ]
    return {"active_version": model_registry.default_version, "deployments": deployments}


class FraudCasePatchRequest(BaseModel):
    assigned_to: Optional[str] = Field(None, max_length=64)
    status: Optional[str] = Field(None, pattern="^(OPEN|IN_REVIEW|ESCALATED)$")
    analyst_notes: Optional[str] = Field(None, max_length=1000)


class FraudCaseResolveRequest(BaseModel):
    resolution_outcome: str = Field(..., pattern="^(CONFIRMED_FRAUD|FALSE_POSITIVE|INCONCLUSIVE)$")
    analyst_notes: str = Field(..., min_length=5, max_length=1000)


@router.get("/cases", status_code=status.HTTP_200_OK, summary="List Fraud Investigation Cases")
async def list_fraud_cases(
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(FraudCase).where(FraudCase.tenant_id == claims.tenant_id).order_by(FraudCase.created_at.desc())
    )
    return [
        {
            "id": c.id,
            "assessment_id": c.assessment_id,
            "transaction_id": c.transaction_id,
            "status": c.status,
            "assigned_to": c.assigned_to,
            "resolution_outcome": c.resolution_outcome,
            "created_at": c.created_at.isoformat() if c.created_at else None,
        }
        for c in res.scalars().all()
    ]


@router.get("/cases/{case_id}", status_code=status.HTTP_200_OK, summary="Get Fraud Case Detail")
async def get_fraud_case(
    case_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(FraudCase).where(FraudCase.id == case_id, FraudCase.tenant_id == claims.tenant_id)
    )
    case = res.scalar_one_or_none()
    if not case:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fraud case not found.")
    return {
        "id": case.id,
        "assessment_id": case.assessment_id,
        "transaction_id": case.transaction_id,
        "status": case.status,
        "assigned_to": case.assigned_to,
        "analyst_notes": case.analyst_notes,
        "resolution_outcome": case.resolution_outcome,
        "resolved_by": case.resolved_by,
        "resolved_at": case.resolved_at.isoformat() if case.resolved_at else None,
    }


@router.patch("/cases/{case_id}", status_code=status.HTTP_200_OK, summary="Update Fraud Investigation Case")
async def patch_fraud_case(
    case_id: str,
    payload: FraudCasePatchRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(FraudCase).where(FraudCase.id == case_id, FraudCase.tenant_id == claims.tenant_id)
    )
    case = res.scalar_one_or_none()
    if not case:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fraud case not found.")
    if payload.assigned_to is not None:
        case.assigned_to = payload.assigned_to
    if payload.status is not None:
        case.status = payload.status
    if payload.analyst_notes is not None:
        case.analyst_notes = payload.analyst_notes
    await session.commit()
    return {"id": case.id, "status": case.status, "assigned_to": case.assigned_to}


@router.post("/cases/{case_id}/resolve", status_code=status.HTTP_200_OK, summary="Resolve Fraud Investigation Case")
async def resolve_fraud_case(
    case_id: str,
    payload: FraudCaseResolveRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    res = await session.execute(
        select(FraudCase).where(FraudCase.id == case_id, FraudCase.tenant_id == claims.tenant_id)
    )
    case = res.scalar_one_or_none()
    if not case:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fraud case not found.")
    case.status = "RESOLVED"
    case.resolution_outcome = payload.resolution_outcome
    case.analyst_notes = payload.analyst_notes
    case.resolved_by = claims.user_id
    case.resolved_at = datetime.now(timezone.utc)

    if payload.resolution_outcome in ("CONFIRMED_FRAUD", "FALSE_POSITIVE"):
        verified_label = "CONFIRMED_FRAUD" if payload.resolution_outcome == "CONFIRMED_FRAUD" else "CONFIRMED_LEGIT"
        session.add(
            FraudFeedback(
                tenant_id=claims.tenant_id,
                assessment_id=case.assessment_id,
                transaction_id=case.transaction_id,
                verified_label=verified_label,
                label_source="CASE_RESOLUTION",
                labeled_by=claims.user_id,
                notes=payload.analyst_notes,
            )
        )
    await session.commit()
    return {"id": case.id, "status": case.status, "resolution_outcome": case.resolution_outcome}
