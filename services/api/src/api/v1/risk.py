from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from typing import Optional

from services.api.src.core.database import get_db_session
from services.api.src.models.entities import Application, Verification, Document, ApplicationStatus
from services.api.src.core.auth import get_current_user, UserClaims, require_permission
from services.api.src.core.risk_engine import risk_engine, RiskAssessmentReport
from services.api.src.core.outbox import outbox
from services.api.src.api.v1.applications import _append_audit_log

router = APIRouter(prefix="/applications/{application_id}/risk-assessment", tags=["Risk & Fraud Engine"])

@router.post("", response_model=RiskAssessmentReport, status_code=status.HTTP_200_OK)
async def assess_application_risk(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session)
):
    """
    Run the explainable risk engine against application, documents, and external verifications.
    Updates application risk score and tier atomically.
    """
    stmt = select(Application).where(
        Application.id == application_id,
        Application.tenant_id == claims.tenant_id
    )
    res = await session.execute(stmt)
    app_entity = res.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")

    # Fetch verifications
    v_stmt = select(Verification).where(
        Verification.application_id == application_id,
        Verification.tenant_id == claims.tenant_id
    )
    v_res = await session.execute(v_stmt)
    verifications = v_res.scalars().all()

    # Determine provider verified status
    provider_verified = any(v.status == "SUCCESS" for v in verifications) if verifications else False

    # Fetch documents
    d_stmt = select(Document).where(
        Document.application_id == application_id,
        Document.tenant_id == claims.tenant_id
    )
    d_res = await session.execute(d_stmt)
    docs = d_res.scalars().all()

    has_quarantined = any(d.ocr_status == "quarantined" for d in docs)
    has_tampered = any(v.status == "FLAGGED_TAMPERED" for v in verifications)
    for d in docs:
        if d.ocr_extracted_data and isinstance(d.ocr_extracted_data, dict):
            forensics = d.ocr_extracted_data.get("_forensics", {})
            if forensics.get("is_tampered"):
                has_tampered = True
                break

    validation_status = "FAILED" if (has_quarantined or has_tampered) else ("PASSED" if docs else "FLAGGED")

    # Run risk engine
    report = risk_engine.assess(
        application_id=app_entity.id,
        tenant_id=claims.tenant_id,
        validation_status=validation_status,
        provider_verified=provider_verified,
        tamper_detected=has_tampered
    )

    # Persist risk results on application
    app_entity.risk_score = report.total_risk_score
    app_entity.risk_tier = report.risk_tier

    # Outbox event
    await outbox.enqueue(
        session=session,
        tenant_id=claims.tenant_id,
        topic="kyc.risk.assessed",
        payload={
            "application_id": app_entity.id,
            "risk_score": report.total_risk_score,
            "risk_tier": report.risk_tier,
            "recommendation": report.recommendation
        }
    )

    await _append_audit_log(
        session=session,
        tenant_id=claims.tenant_id,
        event_type="RISK_ASSESSMENT_COMPLETED",
        event_data={
            "action": "RISK_ASSESSMENT_COMPLETED",
            "application_id": app_entity.id,
            "risk_score": report.total_risk_score,
            "risk_tier": report.risk_tier,
            "recommendation": report.recommendation,
        },
        actor_id=claims.user_id,
        actor_role=claims.role,
    )

    await session.commit()
    return report
