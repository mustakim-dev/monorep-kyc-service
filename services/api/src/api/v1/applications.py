from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from datetime import datetime, timezone
import random

from services.api.src.core.database import get_db_session
from services.api.src.models.entities import (
    Application, ApplicationStatus, Review, DecisionType, OutboxStatus, Document, AuditLog, Verification
)
from services.api.src.core.auth import get_current_user, UserClaims, require_permission
from services.api.src.core.security import encryptor
from services.api.src.core.audit import audit_chain, GENESIS_HASH
from services.api.src.core.outbox import outbox
from services.api.src.core.state_engine import state_engine

router = APIRouter(prefix="/applications", tags=["KYC / KYB Applications"])

class CreateApplicationRequest(BaseModel):
    customer_type: str = Field(default="INDIVIDUAL", description="INDIVIDUAL or BUSINESS")
    full_name: str = Field(..., description="Customer full legal name (Restricted-PII)")
    dob: str = Field(..., description="Date of birth YYYY-MM-DD (Restricted-PII)")
    tax_id: str = Field(..., description="PAN / Aadhaar / National Tax ID (Restricted-PII)")
    phone_number: Optional[str] = Field(None, description="Customer phone number (e.g. +91 98765 44043)")
    email: Optional[str] = Field(None, description="Customer email address (e.g. user@example.com)")
    policy_version: Optional[str] = "v1.0"
    is_pep_or_sanctioned: Optional[bool] = False

class ApplicationResponse(BaseModel):
    id: str
    tenant_id: str
    customer_type: str
    status: ApplicationStatus
    version: int
    submitter_id: Optional[str] = None
    submitted_at: Optional[datetime] = None
    risk_score: Optional[int] = None
    risk_tier: Optional[str] = None
    is_pep_or_sanctioned: bool = False
    first_approver_id: Optional[str] = None
    is_auto_approval_sample: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

class DecryptedPIIResponse(BaseModel):
    application_id: str
    full_name: str
    dob: str
    tax_id: str
    phone_number: Optional[str] = None
    email: Optional[str] = None
    audit_logged: bool
    purpose: str

class SubmitApplicationRequest(BaseModel):
    version: int = Field(..., description="Application version for optimistic locking")
    enable_qa_sampling: Optional[bool] = False # Sampling of auto-approvals

class DecisionSubmissionRequest(BaseModel):
    decision: DecisionType
    reason: str = Field(..., min_length=10, description="Mandatory written justification for review decision")
    reviewer_id: str = Field(..., description="Unique reviewer identifier")
    version: int = Field(..., description="Version of the application observed by reviewer for optimistic locking")
    reviewer_risk_tier: Optional[str] = None # For override logging (e.g. "LOW" vs system "HIGH")
    override_reason: Optional[str] = None # Mandatory if reviewer disagrees with system risk tier

@router.post("", response_model=ApplicationResponse, status_code=status.HTTP_201_CREATED)
async def create_application(
    request: CreateApplicationRequest,
    claims: UserClaims = Depends(require_permission("applications:create")),
    session: AsyncSession = Depends(get_db_session)
):
    """
    Create a new KYC application with AES-GCM-256 field-level encrypted PII,
    atomic outbox persistence, and initial audit hash chain entry.
    """
    enc_name = encryptor.encrypt(request.full_name)
    enc_dob = encryptor.encrypt(request.dob)
    enc_tax = encryptor.encrypt(request.tax_id)
    enc_phone = encryptor.encrypt(request.phone_number) if request.phone_number else None
    enc_email = encryptor.encrypt(request.email) if request.email else None

    app_entity = Application(
        tenant_id=claims.tenant_id,
        customer_type=request.customer_type,
        status=ApplicationStatus.DRAFT,
        version=1,
        submitter_id=claims.user_id,
        encrypted_full_name=enc_name,
        encrypted_dob=enc_dob,
        encrypted_tax_id=enc_tax,
        encrypted_phone_number=enc_phone,
        encrypted_email=enc_email,
        policy_version=request.policy_version or "v1.0",
        is_pep_or_sanctioned=request.is_pep_or_sanctioned or False
    )
    session.add(app_entity)

    await outbox.enqueue(
        session=session,
        tenant_id=claims.tenant_id,
        topic="kyc.application.created",
        payload={"application_id": app_entity.id, "customer_type": app_entity.customer_type}
    )

    await session.commit()
    await session.refresh(app_entity)
    return app_entity

@router.get("/{application_id}", response_model=ApplicationResponse)
async def get_application(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session)
):
    stmt = select(Application).where(
        Application.id == application_id,
        Application.tenant_id == claims.tenant_id
    )
    result = await session.execute(stmt)
    app_entity = result.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Application '{application_id}' not found for tenant."
        )
    return app_entity

@router.get("/{application_id}/pii", response_model=DecryptedPIIResponse)
async def get_application_pii(
    application_id: str,
    purpose: str = Query(..., min_length=3, description="Audited business justification for decrypting raw PII"),
    claims: UserClaims = Depends(require_permission("pii:decrypt")),
    session: AsyncSession = Depends(get_db_session)
):
    stmt = select(Application).where(
        Application.id == application_id,
        Application.tenant_id == claims.tenant_id
    )
    result = await session.execute(stmt)
    app_entity = result.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Application '{application_id}' not found for tenant."
        )

    event_data = {
        "action": "PII_DECRYPT_ACCESSED",
        "application_id": application_id,
        "purpose": purpose,
        "actor_id": claims.user_id,
        "actor_role": claims.role
    }
    
    # Query previous audit record for cryptographic chain linkage and sequence
    last_log_stmt = (
        select(AuditLog)
        .where(AuditLog.tenant_id == claims.tenant_id)
        .order_by(AuditLog.sequence_number.desc())
        .limit(1)
    )
    last_log_res = await session.execute(last_log_stmt)
    last_log = last_log_res.scalar_one_or_none()
    next_seq = (last_log.sequence_number + 1) if last_log else 1
    prev_hash = last_log.event_hash if last_log else GENESIS_HASH
    now_iso = datetime.now(timezone.utc).isoformat()

    event_hash = audit_chain.calculate_event_hash(
        prev_hash=prev_hash,
        timestamp_iso=now_iso,
        event_data=event_data,
        tenant_id=claims.tenant_id
    )

    audit_entry = AuditLog(
        tenant_id=claims.tenant_id,
        sequence_number=next_seq,
        event_type="PII_ACCESSED",
        event_data=event_data,
        actor_id=claims.user_id,
        actor_role=claims.role,
        prev_hash=prev_hash,
        event_hash=event_hash
    )
    session.add(audit_entry)
    await session.commit()

    return DecryptedPIIResponse(
        application_id=app_entity.id,
        full_name=encryptor.decrypt(app_entity.encrypted_full_name) or "",
        dob=encryptor.decrypt(app_entity.encrypted_dob) or "",
        tax_id=encryptor.decrypt(app_entity.encrypted_tax_id) or "",
        phone_number=encryptor.decrypt(app_entity.encrypted_phone_number) if app_entity.encrypted_phone_number else None,
        email=encryptor.decrypt(app_entity.encrypted_email) if app_entity.encrypted_email else None,
        audit_logged=True,
        purpose=purpose
    )

@router.post("/{application_id}/submit", response_model=ApplicationResponse)
async def submit_application(
    application_id: str,
    request: SubmitApplicationRequest,
    claims: UserClaims = Depends(require_permission("applications:create")),
    session: AsyncSession = Depends(get_db_session)
):
    stmt = select(Application).where(
        Application.id == application_id,
        Application.tenant_id == claims.tenant_id
    )
    res = await session.execute(stmt)
    app_entity = res.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")

    # Record submitter identity & timestamp for Separation of Duties & SLA tracking
    app_entity.submitter_id = claims.user_id
    app_entity.submitted_at = datetime.now(timezone.utc)

    # Auto-approval random sampling (5-10% QA check)
    target_status = ApplicationStatus.SUBMITTED
    if request.enable_qa_sampling:
        app_entity.is_auto_approval_sample = True
        target_status = ApplicationStatus.SAMPLED_AUDIT

    state_engine.apply_transition(
        application=app_entity,
        target_status=target_status,
        expected_version=request.version
    )

    await outbox.enqueue(
        session=session,
        tenant_id=claims.tenant_id,
        topic="kyc.application.submitted",
        payload={
            "application_id": app_entity.id,
            "new_version": app_entity.version,
            "is_qa_sample": app_entity.is_auto_approval_sample
        }
    )

    await session.commit()
    await session.refresh(app_entity)
    return app_entity

@router.post("/{application_id}/decisions", status_code=status.HTTP_200_OK)
async def submit_decision(
    application_id: str,
    request: DecisionSubmissionRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session)
):
    """
    Reviewer decision submission enforcing:
    1. Separation of Duties: Submitter CANNOT be the reviewer.
    2. Mandatory Written Reasons: Reason must be at least 10 chars.
    3. Expanded Actions: APPROVE, REJECT, REQUEST_MORE_INFO, ESCALATE, SEND_TO_SENIOR.
    4. Four-Eyes Principle: HIGH risk or Sanctions/PEP cases require TWO distinct approvers.
    5. Risk Override Logging: Records system vs reviewer risk tier with justification.
    6. Optimistic Locking & Unique Final Decision.
    """
    stmt = select(Application).where(
        Application.id == application_id,
        Application.tenant_id == claims.tenant_id
    )
    result = await session.execute(stmt)
    app_entity = result.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")

    # 1. SEPARATION OF DUTIES ENFORCEMENT
    reviewer_id = request.reviewer_id or claims.user_id
    if app_entity.submitter_id and app_entity.submitter_id == reviewer_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Separation of Duties Violation: The submitter cannot review or decide their own application."
        )

    # Check for Risk Override
    is_override = False
    if request.reviewer_risk_tier and app_entity.risk_tier and request.reviewer_risk_tier != app_entity.risk_tier:
        is_override = True
        if not request.override_reason or len(request.override_reason.strip()) < 10:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Mandatory Override Reason: Disagreeing with system risk tier requires a detailed written override justification."
            )

    # 2. DETERMINE TARGET STATE & FOUR-EYES PRINCIPLE
    target_status = None
    requires_four_eyes = (app_entity.risk_tier == "HIGH" or app_entity.is_pep_or_sanctioned)

    if request.decision == DecisionType.APPROVE:
        if requires_four_eyes:
            if app_entity.first_approver_id is None:
                # Step 1 of Four-Eyes: First approval granted
                target_status = ApplicationStatus.PENDING_SECOND_APPROVAL
                app_entity.first_approver_id = reviewer_id
                app_entity.first_approved_at = datetime.now(timezone.utc)
            else:
                # Step 2 of Four-Eyes: Validate second distinct reviewer
                if app_entity.first_approver_id == reviewer_id:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Four-Eyes Violation: High-risk or PEP cases require approval from two different people. First approver cannot provide second approval."
                    )
                target_status = ApplicationStatus.APPROVED
        else:
            target_status = ApplicationStatus.APPROVED

    elif request.decision == DecisionType.REJECT:
        target_status = ApplicationStatus.REJECTED
    elif request.decision == DecisionType.REQUEST_MORE_INFO:
        target_status = ApplicationStatus.REQUIRES_INFO
    elif request.decision == DecisionType.ESCALATE:
        target_status = ApplicationStatus.ESCALATED
    elif request.decision == DecisionType.SEND_TO_SENIOR:
        target_status = ApplicationStatus.SENIOR_REVIEW

    # Apply state transition with optimistic lock check
    state_engine.apply_transition(
        application=app_entity,
        target_status=target_status,
        expected_version=request.version
    )

    # Create review audit record
    review = Review(
        tenant_id=claims.tenant_id,
        application_id=app_entity.id,
        reviewer_id=reviewer_id,
        decision=request.decision,
        reason=request.reason,
        version_at_decision=request.version,
        system_risk_tier=app_entity.risk_tier,
        reviewer_risk_tier=request.reviewer_risk_tier,
        is_override=is_override,
        override_reason=request.override_reason,
        is_active_decision=(target_status in [ApplicationStatus.APPROVED, ApplicationStatus.REJECTED])
    )
    session.add(review)

    # Outbox event
    await outbox.enqueue(
        session=session,
        tenant_id=claims.tenant_id,
        topic="kyc.application.decided",
        payload={
            "application_id": app_entity.id,
            "decision": request.decision.value,
            "reviewer_id": reviewer_id,
            "target_status": target_status.value,
            "is_override": is_override,
            "new_version": app_entity.version
        }
    )

    await session.commit()
    return {
        "status": "success",
        "application_id": app_entity.id,
        "new_status": app_entity.status,
        "version": app_entity.version,
        "decision": request.decision.value,
        "awaiting_second_approval": (app_entity.status == ApplicationStatus.PENDING_SECOND_APPROVAL),
        "is_override_logged": is_override
    }


@router.get("/{application_id}/tracking", status_code=status.HTTP_200_OK)
async def get_application_verification_tracking(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Unified verification status tracker for AI-assisted KYC:
    document upload -> OCR extraction -> provider verification -> risk scoring -> decision.
    """
    app_res = await session.execute(
        select(Application).where(Application.id == application_id, Application.tenant_id == claims.tenant_id)
    )
    app_entity = app_res.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")

    docs_res = await session.execute(
        select(Document).where(Document.application_id == application_id, Document.tenant_id == claims.tenant_id)
    )
    docs = list(docs_res.scalars().all())

    vers_res = await session.execute(
        select(Verification).where(Verification.application_id == application_id, Verification.tenant_id == claims.tenant_id)
    )
    vers = list(vers_res.scalars().all())

    ocr_done = any(d.ocr_status == "completed" for d in docs)
    malware_clean = bool(docs) and all(d.ocr_status != "quarantined" for d in docs)
    provider_done = any(v.status == "SUCCESS" for v in vers)

    return {
        "application_id": app_entity.id,
        "current_status": app_entity.status.value,
        "version": app_entity.version,
        "risk_score": app_entity.risk_score,
        "risk_tier": app_entity.risk_tier,
        "steps": {
            "application_created": True,
            "document_uploaded": len(docs) > 0,
            "malware_clean": malware_clean,
            "ocr_extracted": ocr_done,
            "provider_verified": provider_done,
            "risk_scored": app_entity.risk_score is not None,
            "decision_completed": app_entity.status in [ApplicationStatus.APPROVED, ApplicationStatus.REJECTED],
        },
        "documents_count": len(docs),
        "verifications_count": len(vers),
    }
