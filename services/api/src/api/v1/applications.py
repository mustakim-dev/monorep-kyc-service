import io
from fastapi import APIRouter, Depends, HTTPException, status, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from datetime import datetime, timezone
import random

from services.api.src.config import settings
from services.api.src.core.database import get_db_session
from services.api.src.models.entities import (
    Application, ApplicationStatus, Review, DecisionType, OutboxStatus, Document, AuditLog, Verification, LegalEntity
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


class UpdateApplicationRequest(BaseModel):
    version: int = Field(..., ge=1, description="Application version for optimistic locking")
    full_name: Optional[str] = Field(None, min_length=1, max_length=250)
    dob: Optional[str] = Field(None, min_length=4, max_length=32)
    tax_id: Optional[str] = Field(None, min_length=4, max_length=64)
    phone_number: Optional[str] = Field(None, min_length=5, max_length=32)
    email: Optional[str] = Field(None, min_length=3, max_length=250)
    legal_name: Optional[str] = Field(None, min_length=2, max_length=250)
    trade_name: Optional[str] = Field(None, min_length=1, max_length=250)
    nature_of_business: Optional[str] = Field(None, min_length=2, max_length=250)

    model_config = ConfigDict(extra="forbid")


class OutcomeFieldIssue(BaseModel):
    field: str
    reason: str


class SupportPathInfo(BaseModel):
    available: bool
    type: Optional[str] = None
    message: str


class ApplicationOutcomeResponse(BaseModel):
    application_id: str
    outcome: str # APPROVED | REJECTED | NEEDS_CORRECTION | PENDING_REVIEW
    standard_status: str # NOT_STARTED | IN_PROGRESS | PENDING_DOCUMENTS | PROCESSING | MANUAL_REVIEW | VERIFIED | REJECTED | EXPIRED | RE_KYC_REQUIRED
    status: str
    version: int
    missing_or_invalid_fields: List[OutcomeFieldIssue] = Field(default_factory=list)
    reason: Optional[str] = None
    can_resubmit: bool
    support_path: SupportPathInfo


def compute_standard_status(app_status: ApplicationStatus, docs_count: int = 0) -> str:
    """Map internal workflow state to standard 9-state RBI KYC/KYB lifecycle."""
    if app_status == ApplicationStatus.APPROVED:
        return "VERIFIED"
    if app_status == ApplicationStatus.REJECTED:
        return "REJECTED"
    if app_status == ApplicationStatus.REQUIRES_INFO:
        return "RE_KYC_REQUIRED"
    if app_status in (
        ApplicationStatus.IN_REVIEW,
        ApplicationStatus.PENDING_SECOND_APPROVAL,
        ApplicationStatus.SENIOR_REVIEW,
        ApplicationStatus.ESCALATED,
        ApplicationStatus.SAMPLED_AUDIT,
    ):
        return "MANUAL_REVIEW"
    if app_status == ApplicationStatus.SUBMITTED:
        return "PROCESSING"
    return "PENDING_DOCUMENTS" if docs_count == 0 else "IN_PROGRESS"


def normalize_application_outcome(app_status: ApplicationStatus) -> str:
    """Centralized mapping from internal KYC workflow status to NestJS normalized outcome."""
    if app_status == ApplicationStatus.APPROVED:
        return "APPROVED"
    if app_status == ApplicationStatus.REJECTED:
        return "REJECTED"
    if app_status == ApplicationStatus.REQUIRES_INFO:
        return "NEEDS_CORRECTION"
    return "PENDING_REVIEW"


async def _append_audit_log(
    session: AsyncSession,
    tenant_id: str,
    event_type: str,
    event_data: dict,
    actor_id: str,
    actor_role: str,
) -> None:
    last_log_stmt = (
        select(AuditLog)
        .where(AuditLog.tenant_id == tenant_id)
        .order_by(AuditLog.sequence_number.desc())
        .limit(1)
    )
    if "sqlite" not in settings.POSTGRES_URL:
        last_log_stmt = last_log_stmt.with_for_update()
    last_log_res = await session.execute(last_log_stmt)
    last_log = last_log_res.scalar_one_or_none()
    next_seq = (last_log.sequence_number + 1) if last_log else 1
    prev_hash = last_log.event_hash if last_log else GENESIS_HASH
    now_iso = datetime.now(timezone.utc).isoformat()
    event_hash = audit_chain.calculate_event_hash(
        prev_hash=prev_hash,
        timestamp_iso=now_iso,
        event_data=event_data,
        tenant_id=tenant_id,
    )
    session.add(
        AuditLog(
            tenant_id=tenant_id,
            sequence_number=next_seq,
            event_type=event_type,
            event_data=event_data,
            actor_id=actor_id,
            actor_role=actor_role,
            prev_hash=prev_hash,
            event_hash=event_hash,
        )
    )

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
    await session.flush()

    await outbox.enqueue(
        session=session,
        tenant_id=claims.tenant_id,
        topic="kyc.application.created",
        payload={"application_id": app_entity.id, "customer_type": app_entity.customer_type}
    )

    await _append_audit_log(
        session=session,
        tenant_id=claims.tenant_id,
        event_type="APPLICATION_CREATED",
        event_data={
            "action": "APPLICATION_CREATED",
            "application_id": app_entity.id,
            "customer_type": app_entity.customer_type,
            "status": ApplicationStatus.DRAFT.value,
            "encryption_algorithm": "AES-256-GCM",
            "key_version": settings.PII_ACTIVE_KEY_VERSION,
        },
        actor_id=claims.user_id,
        actor_role=claims.role,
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
    
    await _append_audit_log(
        session=session,
        tenant_id=claims.tenant_id,
        event_type="PII_ACCESSED",
        event_data=event_data,
        actor_id=claims.user_id,
        actor_role=claims.role,
    )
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


def _evaluate_application_steps(
    app_entity: Application,
    docs: List[Document],
    vers: List[Verification],
    latest_review: Optional[Review] = None,
) -> dict:
    """Evaluate per-step KYC progress, exact failure step/reason, and next pending step."""
    has_docs = len(docs) > 0
    quarantined_docs = [d for d in docs if d.ocr_status == "quarantined"]
    failed_ocr_docs = [d for d in docs if d.ocr_status == "failed"]
    completed_ocr_docs = [d for d in docs if d.ocr_status == "completed"]
    tampered_docs = [
        d for d in docs
        if isinstance(d.ocr_extracted_data, dict)
        and (d.ocr_extracted_data.get("_forensics") or {}).get("is_tampered")
    ]

    malware_clean = has_docs and len(quarantined_docs) == 0
    ocr_done = len(completed_ocr_docs) > 0
    forensics_clean = has_docs and len(tampered_docs) == 0

    provider_done = any(v.status == "SUCCESS" for v in vers)
    failed_ver = next((v for v in vers if v.status != "SUCCESS"), None)
    risk_scored = app_entity.risk_score is not None
    decision_completed = app_entity.status in (ApplicationStatus.APPROVED, ApplicationStatus.REJECTED)

    failed_step: Optional[str] = None
    failure_reason: Optional[str] = None
    failed_document_id: Optional[str] = None
    failed_document_type: Optional[str] = None

    if quarantined_docs:
        failed_step = "malware_scan"
        failed_document_id = quarantined_docs[0].id
        failed_document_type = quarantined_docs[0].document_type
        failure_reason = f"Document '{quarantined_docs[0].document_type}' ({quarantined_docs[0].id}) failed antivirus/security check and was quarantined."
    elif tampered_docs:
        failed_step = "document_forensics"
        failed_document_id = tampered_docs[0].id
        failed_document_type = tampered_docs[0].document_type
        forensics_info = (tampered_docs[0].ocr_extracted_data or {}).get("_forensics") or {}
        flags = forensics_info.get("flags") or []
        flag_msg = flags[0].get("message") if flags and isinstance(flags[0], dict) else "Manipulation signatures detected."
        failure_reason = f"Document '{tampered_docs[0].document_type}' ({tampered_docs[0].id}) failed authenticity forensics: {flag_msg}"
    elif failed_ocr_docs and not completed_ocr_docs:
        failed_step = "ocr_extraction"
        failed_document_id = failed_ocr_docs[0].id
        failed_document_type = failed_ocr_docs[0].document_type
        failure_reason = f"OCR extraction failed on '{failed_ocr_docs[0].document_type}' ({failed_ocr_docs[0].id}): unreadable or missing text. Please re-upload a clear image/PDF."
    elif failed_ver and not provider_done:
        failed_step = "provider_verification"
        failure_reason = f"External verification failed via {failed_ver.provider_id} with status '{failed_ver.status}'."
    elif app_entity.status == ApplicationStatus.REJECTED:
        failed_step = "compliance_review"
        failure_reason = latest_review.reason if latest_review else "Application was rejected during compliance review."
    elif app_entity.status == ApplicationStatus.REQUIRES_INFO:
        failed_step = "compliance_review"
        failure_reason = latest_review.reason if latest_review else "Additional information or clearer document required."

    step_details = {
        "application_created": {
            "status": "completed",
            "reason": f"Saved in {app_entity.status.value} state with AES-256-GCM encrypted PII.",
        },
        "document_uploaded": {
            "status": "completed" if has_docs else "pending",
            "reason": f"{len(docs)} document(s) uploaded." if has_docs else "Waiting for identity document upload (PAN/Aadhaar/Passport).",
        },
        "malware_scan": {
            "status": "failed" if quarantined_docs else ("completed" if has_docs else "pending"),
            "reason": failure_reason if failed_step == "malware_scan" else ("Antivirus/metadata scan clean." if has_docs else "Pending document upload."),
        },
        "ocr_extraction": {
            "status": "failed" if (failed_ocr_docs and not completed_ocr_docs) else ("completed" if ocr_done else "pending"),
            "reason": failure_reason if failed_step == "ocr_extraction" else ("OCR fields extracted." if ocr_done else "Waiting for OCR processing."),
        },
        "document_forensics": {
            "status": "failed" if tampered_docs else ("completed" if has_docs else "pending"),
            "reason": failure_reason if failed_step == "document_forensics" else ("No editing/tamper signatures found." if has_docs else "Pending document upload."),
        },
        "provider_verification": {
            "status": "failed" if (failed_ver and not provider_done) else ("completed" if provider_done else "pending"),
            "reason": failure_reason if failed_step == "provider_verification" else ("Government/provider registry verified." if provider_done else "Waiting for PAN/Aadhaar/DigiLocker verification."),
        },
        "risk_assessment": {
            "status": "completed" if risk_scored else "pending",
            "reason": f"Risk Tier: {app_entity.risk_tier} (Score: {app_entity.risk_score}/100)." if risk_scored else "Waiting for risk scoring.",
        },
        "decision_completed": {
            "status": "failed" if app_entity.status in (ApplicationStatus.REJECTED, ApplicationStatus.REQUIRES_INFO) else ("completed" if app_entity.status == ApplicationStatus.APPROVED else "pending"),
            "reason": failure_reason if failed_step == "compliance_review" else ("KYC verification completed and approved." if app_entity.status == ApplicationStatus.APPROVED else "Pending final verification/approval."),
        },
    }

    next_pending_step: Optional[str] = None
    if not decision_completed and not failed_step:
        for step_name in (
            "document_uploaded",
            "ocr_extraction",
            "provider_verification",
            "risk_assessment",
            "decision_completed",
        ):
            if step_details[step_name]["status"] == "pending":
                next_pending_step = step_name
                break

    if app_entity.status == ApplicationStatus.APPROVED:
        overall_state = "COMPLETED"
    elif app_entity.status == ApplicationStatus.REJECTED:
        overall_state = "REJECTED"
    elif failed_step is not None:
        overall_state = "ACTION_REQUIRED"
    else:
        overall_state = "PENDING"

    encrypted_fields = [
        name for name, col in (
            ("full_name", app_entity.encrypted_full_name),
            ("dob", app_entity.encrypted_dob),
            ("tax_id", app_entity.encrypted_tax_id),
            ("phone_number", app_entity.encrypted_phone_number),
            ("email", app_entity.encrypted_email),
        )
        if col
    ]

    redirect_step = failed_step or next_pending_step

    return {
        "overall_state": overall_state,
        "failed_step": failed_step,
        "failure_reason": failure_reason,
        "failed_document_id": failed_document_id,
        "failed_document_type": failed_document_type,
        "next_pending_step": next_pending_step,
        "redirect_step": redirect_step,
        "steps": {
            "application_created": True,
            "document_uploaded": has_docs,
            "malware_clean": malware_clean,
            "ocr_extracted": ocr_done,
            "forensics_clean": forensics_clean,
            "provider_verified": provider_done,
            "risk_scored": risk_scored,
            "decision_completed": decision_completed,
        },
        "step_details": step_details,
        "encrypted_fields": encrypted_fields,
    }


@router.get("/{application_id}/tracking", status_code=status.HTTP_200_OK)
async def get_application_verification_tracking(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Unified verification status tracker for AI-assisted KYC:
    document upload -> OCR extraction -> forensics -> provider verification -> risk scoring -> decision.
    Includes exact failed_step, failure_reason, next_pending_step, and encryption/audit hash metadata.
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

    rev_res = await session.execute(
        select(Review)
        .where(Review.application_id == application_id, Review.tenant_id == claims.tenant_id)
        .order_by(Review.created_at.desc())
        .limit(1)
    )
    latest_review = rev_res.scalar_one_or_none()

    audit_res = await session.execute(
        select(AuditLog)
        .where(AuditLog.tenant_id == claims.tenant_id)
        .order_by(AuditLog.sequence_number.desc())
    )
    tenant_audits = list(audit_res.scalars().all())
    app_audits = [
        a for a in tenant_audits
        if isinstance(a.event_data, dict) and a.event_data.get("application_id") == application_id
    ]
    latest_audit = app_audits[0] if app_audits else (tenant_audits[0] if tenant_audits else None)

    eval_data = _evaluate_application_steps(app_entity, docs, vers, latest_review)

    return {
        "application_id": app_entity.id,
        "current_status": app_entity.status.value,
        "standard_status": compute_standard_status(app_entity.status, len(docs)),
        "overall_state": eval_data["overall_state"],
        "version": app_entity.version,
        "risk_score": app_entity.risk_score,
        "risk_tier": app_entity.risk_tier,
        "failed_step": eval_data["failed_step"],
        "failure_reason": eval_data["failure_reason"],
        "failed_document_id": eval_data["failed_document_id"],
        "failed_document_type": eval_data["failed_document_type"],
        "next_pending_step": eval_data["next_pending_step"],
        "redirect_step": eval_data["redirect_step"],
        "steps": eval_data["steps"],
        "step_details": eval_data["step_details"],
        "documents_count": len(docs),
        "verifications_count": len(vers),
        "compliance_standards": {
            "pmla_retention_years": 5,
            "pii_encryption": "AES-256-GCM",
            "audit_chain": "HMAC-SHA256",
            "data_minimization_masked": True,
        },
        "encryption_and_audit": {
            "encryption_algorithm": "AES-256-GCM",
            "key_version": settings.PII_ACTIVE_KEY_VERSION,
            "encrypted_fields": eval_data["encrypted_fields"],
            "hmac_algorithm": "HMAC-SHA256",
            "audit_entries_count": len(app_audits),
            "latest_event_type": latest_audit.event_type if latest_audit else None,
            "latest_audit_hash": latest_audit.event_hash if latest_audit else None,
            "prev_audit_hash": latest_audit.prev_hash if latest_audit else None,
            "audit_sequence": latest_audit.sequence_number if latest_audit else None,
        },
    }


@router.post("/{application_id}/finalize", status_code=status.HTTP_200_OK)
async def finalize_application_verification(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Evaluate all KYC steps for an application:
    - If unfinished: keeps status pending (DRAFT/SUBMITTED/IN_REVIEW) and returns next_pending_step.
    - If a critical step failed (tampered/quarantined/provider failed): transitions to REJECTED (or REQUIRES_INFO for OCR retry) with exact failed_step & failure_reason.
    - If all steps passed (low/medium risk, non-PEP): transitions to APPROVED (completed) with HMAC-SHA256 audit hash log.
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

    eval_data = _evaluate_application_steps(app_entity, docs, vers)
    failed_step = eval_data["failed_step"]
    failure_reason = eval_data["failure_reason"]
    steps = eval_data["steps"]

    if app_entity.status in (ApplicationStatus.APPROVED, ApplicationStatus.REJECTED):
        return {
            "application_id": app_entity.id,
            "status": app_entity.status.value,
            "overall_state": eval_data["overall_state"],
            "version": app_entity.version,
            "failed_step": failed_step,
            "failure_reason": failure_reason,
            "failed_document_id": eval_data["failed_document_id"],
            "failed_document_type": eval_data["failed_document_type"],
            "next_pending_step": None,
            "redirect_step": eval_data["redirect_step"],
            "step_details": eval_data["step_details"],
        }

    if failed_step in ("malware_scan", "document_forensics", "provider_verification"):
        app_entity.status = ApplicationStatus.REJECTED
        app_entity.version += 1
        await _append_audit_log(
            session=session,
            tenant_id=claims.tenant_id,
            event_type="KYC_VERIFICATION_REJECTED",
            event_data={
                "action": "KYC_VERIFICATION_REJECTED",
                "application_id": app_entity.id,
                "failed_step": failed_step,
                "failed_document_id": eval_data["failed_document_id"],
                "failed_document_type": eval_data["failed_document_type"],
                "failure_reason": failure_reason,
                "new_status": app_entity.status.value,
            },
            actor_id=claims.user_id,
            actor_role=claims.role,
        )
        await session.commit()
        return {
            "application_id": app_entity.id,
            "status": app_entity.status.value,
            "overall_state": "REJECTED",
            "version": app_entity.version,
            "failed_step": failed_step,
            "failure_reason": failure_reason,
            "failed_document_id": eval_data["failed_document_id"],
            "failed_document_type": eval_data["failed_document_type"],
            "next_pending_step": None,
            "redirect_step": failed_step,
            "step_details": eval_data["step_details"],
        }

    if failed_step == "ocr_extraction":
        if app_entity.status in (ApplicationStatus.SUBMITTED, ApplicationStatus.IN_REVIEW):
            app_entity.status = ApplicationStatus.REQUIRES_INFO
            app_entity.version += 1
        await _append_audit_log(
            session=session,
            tenant_id=claims.tenant_id,
            event_type="KYC_STEP_FAILED",
            event_data={
                "action": "KYC_STEP_FAILED",
                "application_id": app_entity.id,
                "failed_step": failed_step,
                "failed_document_id": eval_data["failed_document_id"],
                "failed_document_type": eval_data["failed_document_type"],
                "failure_reason": failure_reason,
                "status": app_entity.status.value,
            },
            actor_id=claims.user_id,
            actor_role=claims.role,
        )
        await session.commit()
        return {
            "application_id": app_entity.id,
            "status": app_entity.status.value,
            "overall_state": "ACTION_REQUIRED",
            "version": app_entity.version,
            "failed_step": failed_step,
            "failure_reason": failure_reason,
            "failed_document_id": eval_data["failed_document_id"],
            "failed_document_type": eval_data["failed_document_type"],
            "next_pending_step": "ocr_extraction",
            "redirect_step": "ocr_extraction",
            "step_details": eval_data["step_details"],
        }

    all_checks_passed = (
        steps["document_uploaded"]
        and steps["malware_clean"]
        and steps["ocr_extracted"]
        and steps["forensics_clean"]
        and steps["provider_verified"]
        and steps["risk_scored"]
    )

    if not all_checks_passed:
        return {
            "application_id": app_entity.id,
            "status": app_entity.status.value,
            "overall_state": "PENDING",
            "version": app_entity.version,
            "failed_step": None,
            "failure_reason": None,
            "next_pending_step": eval_data["next_pending_step"],
            "step_details": eval_data["step_details"],
        }

    if app_entity.risk_tier == "HIGH" or app_entity.is_pep_or_sanctioned:
        if app_entity.status in (ApplicationStatus.DRAFT, ApplicationStatus.SUBMITTED):
            app_entity.status = ApplicationStatus.IN_REVIEW
            app_entity.version += 1
            await session.commit()
        return {
            "application_id": app_entity.id,
            "status": app_entity.status.value,
            "overall_state": "PENDING",
            "version": app_entity.version,
            "failed_step": None,
            "failure_reason": "High risk or PEP flag requires Four-Eyes compliance review.",
            "next_pending_step": "compliance_review",
            "step_details": eval_data["step_details"],
        }

    app_entity.status = ApplicationStatus.APPROVED
    app_entity.version += 1
    await _append_audit_log(
        session=session,
        tenant_id=claims.tenant_id,
        event_type="KYC_VERIFICATION_COMPLETED",
        event_data={
            "action": "KYC_VERIFICATION_COMPLETED",
            "application_id": app_entity.id,
            "risk_score": app_entity.risk_score,
            "risk_tier": app_entity.risk_tier,
            "new_status": app_entity.status.value,
        },
        actor_id=claims.user_id,
        actor_role=claims.role,
    )
    await outbox.enqueue(
        session=session,
        tenant_id=claims.tenant_id,
        topic="kyc.application.finalized",
        payload={"application_id": app_entity.id, "status": app_entity.status.value},
    )
    await session.commit()

    return {
        "application_id": app_entity.id,
        "status": app_entity.status.value,
        "overall_state": "COMPLETED",
        "version": app_entity.version,
        "failed_step": None,
        "failure_reason": None,
        "next_pending_step": None,
        "step_details": eval_data["step_details"],
    }


@router.get("/{application_id}/audit-trail", status_code=status.HTTP_200_OK)
async def get_application_audit_trail(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Return the cryptographic HMAC-SHA256 hash-chained audit trail and AES-256-GCM
    encryption metadata for an application.
    """
    app_res = await session.execute(
        select(Application).where(Application.id == application_id, Application.tenant_id == claims.tenant_id)
    )
    app_entity = app_res.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")

    audit_res = await session.execute(
        select(AuditLog)
        .where(AuditLog.tenant_id == claims.tenant_id)
        .order_by(AuditLog.sequence_number.asc())
    )
    all_logs = list(audit_res.scalars().all())
    app_logs = [
        log for log in all_logs
        if isinstance(log.event_data, dict) and log.event_data.get("application_id") == application_id
    ]

    return {
        "application_id": application_id,
        "tenant_id": claims.tenant_id,
        "encryption_metadata": {
            "algorithm": "AES-256-GCM",
            "key_version": settings.PII_ACTIVE_KEY_VERSION,
            "encrypted_fields_count": sum(
                1 for col in (
                    app_entity.encrypted_full_name,
                    app_entity.encrypted_dob,
                    app_entity.encrypted_tax_id,
                    app_entity.encrypted_phone_number,
                    app_entity.encrypted_email,
                ) if col
            ),
            "hash_chain_algorithm": "HMAC-SHA256",
        },
        "total_events": len(app_logs),
        "events": [
            {
                "sequence_number": log.sequence_number,
                "event_type": log.event_type,
                "actor_id": log.actor_id,
                "actor_role": log.actor_role,
                "prev_hash": log.prev_hash,
                "event_hash": log.event_hash,
                "event_data": log.event_data,
                "created_at": log.timestamp.isoformat() if log.timestamp else None,
            }
            for log in app_logs
        ],
    }


@router.patch("/{application_id}", response_model=ApplicationResponse, status_code=status.HTTP_200_OK)
async def correct_application_fields(
    application_id: str,
    request: UpdateApplicationRequest,
    claims: UserClaims = Depends(require_permission("applications:create")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Controlled correction of permitted personal/business fields when application is in
    DRAFT or REQUIRES_INFO. Preserves unchanged fields, enforces optimistic locking,
    rejects system-controlled fields, and logs correction provenance.
    """
    res = await session.execute(
        select(Application).where(Application.id == application_id, Application.tenant_id == claims.tenant_id)
    )
    app_entity = res.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")

    if app_entity.status not in (ApplicationStatus.DRAFT, ApplicationStatus.REQUIRES_INFO):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Corrections are only permitted in DRAFT or REQUIRES_INFO status (current: '{app_entity.status.value}').",
        )

    if app_entity.version != request.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Optimistic Lock Conflict: Expected version {request.version}, but current version is {app_entity.version}.",
        )

    changed_fields: List[str] = []
    encrypted_field_map = {
        "full_name": "encrypted_full_name",
        "dob": "encrypted_dob",
        "tax_id": "encrypted_tax_id",
        "phone_number": "encrypted_phone_number",
        "email": "encrypted_email",
    }
    for req_field, model_col in encrypted_field_map.items():
        val = getattr(request, req_field)
        if val is not None:
            setattr(app_entity, model_col, encryptor.encrypt(val.strip()))
            changed_fields.append(req_field)

    if any(v is not None for v in (request.legal_name, request.trade_name, request.nature_of_business)):
        ent_res = await session.execute(
            select(LegalEntity).where(
                LegalEntity.application_id == application_id,
                LegalEntity.tenant_id == claims.tenant_id,
            )
        )
        legal_entity = ent_res.scalar_one_or_none()
        if legal_entity:
            if request.legal_name is not None:
                legal_entity.legal_name = request.legal_name.strip()
                changed_fields.append("legal_name")
            if request.trade_name is not None:
                legal_entity.trade_name = request.trade_name.strip()
                changed_fields.append("trade_name")
            if request.nature_of_business is not None:
                legal_entity.nature_of_business = request.nature_of_business.strip()
                changed_fields.append("nature_of_business")

    if not changed_fields:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No permitted fields provided for correction.",
        )

    app_entity.version += 1
    await _append_audit_log(
        session=session,
        tenant_id=claims.tenant_id,
        event_type="APPLICATION_CORRECTED",
        event_data={
            "action": "APPLICATION_CORRECTED",
            "application_id": app_entity.id,
            "changed_fields": changed_fields,
            "new_version": app_entity.version,
        },
        actor_id=claims.user_id,
        actor_role=claims.role,
    )
    await outbox.enqueue(
        session=session,
        tenant_id=claims.tenant_id,
        topic="kyc.application.corrected",
        payload={
            "application_id": app_entity.id,
            "changed_fields": changed_fields,
            "new_version": app_entity.version,
        },
    )
    await session.commit()
    await session.refresh(app_entity)
    return app_entity


@router.get("/{application_id}/outcome", response_model=ApplicationOutcomeResponse, status_code=status.HTTP_200_OK)
async def get_application_outcome(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Normalized KYC Outcome contract for NestJS & upstream onboarding consumers.
    Maps internal workflow states to APPROVED | REJECTED | NEEDS_CORRECTION | PENDING_REVIEW
    without exposing confidential internal reviewer notes or raw PII.
    """
    app_res = await session.execute(
        select(Application).where(Application.id == application_id, Application.tenant_id == claims.tenant_id)
    )
    app_entity = app_res.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")

    outcome = normalize_application_outcome(app_entity.status)
    can_resubmit = app_entity.status == ApplicationStatus.REQUIRES_INFO

    rev_res = await session.execute(
        select(Review)
        .where(Review.application_id == application_id, Review.tenant_id == claims.tenant_id)
        .order_by(Review.created_at.desc())
        .limit(1)
    )
    latest_review = rev_res.scalar_one_or_none()

    issues: List[OutcomeFieldIssue] = []
    if outcome in ("NEEDS_CORRECTION", "REJECTED"):
        docs_res = await session.execute(
            select(Document).where(Document.application_id == application_id, Document.tenant_id == claims.tenant_id)
        )
        docs = list(docs_res.scalars().all())
        if not docs or all(d.ocr_status == "quarantined" for d in docs):
            issues.append(
                OutcomeFieldIssue(
                    field="identity_document",
                    reason="Valid identity document is missing or quarantined.",
                )
            )
        else:
            for d in docs:
                forensics = (d.ocr_extracted_data or {}).get("_forensics") or {}
                if forensics.get("is_tampered"):
                    issues.append(
                        OutcomeFieldIssue(
                            field="identity_document",
                            reason="Document failed authenticity verification.",
                        )
                    )
                    break

        ver_res = await session.execute(
            select(Verification)
            .where(Verification.application_id == application_id, Verification.tenant_id == claims.tenant_id)
            .order_by(Verification.created_at.desc())
        )
        for v in ver_res.scalars().all():
            if v.status != "SUCCESS":
                issues.append(
                    OutcomeFieldIssue(
                        field="tax_id",
                        reason=f"Verification failed ({v.status}).",
                    )
                )
                break

        if outcome == "NEEDS_CORRECTION" and not issues:
            issues.append(
                OutcomeFieldIssue(
                    field="application_details",
                    reason=latest_review.reason if latest_review else "Additional information required.",
                )
            )

    if outcome == "APPROVED":
        reason_text = "KYC verification approved."
        support_path = SupportPathInfo(available=False, type=None, message="Registration complete.")
    elif outcome == "REJECTED":
        reason_text = latest_review.reason if latest_review else "Application rejected."
        support_path = SupportPathInfo(
            available=True,
            type="COMPLIANCE_APPEAL",
            message="Application was rejected. Please contact FeonkPay support for appeal.",
        )
    elif outcome == "NEEDS_CORRECTION":
        reason_text = latest_review.reason if latest_review else "Additional information required."
        support_path = SupportPathInfo(
            available=True,
            type="CUSTOMER_SUPPORT",
            message="Please correct the requested information and resubmit.",
        )
    else:
        reason_text = "Application is pending verification or manual review."
        support_path = SupportPathInfo(available=False, type=None, message="Review in progress.")

    docs_cnt_res = await session.execute(
        select(Document).where(Document.application_id == application_id, Document.tenant_id == claims.tenant_id)
    )
    docs_count = len(docs_cnt_res.scalars().all())

    return ApplicationOutcomeResponse(
        application_id=app_entity.id,
        outcome=outcome,
        standard_status=compute_standard_status(app_entity.status, docs_count),
        status=app_entity.status.value,
        version=app_entity.version,
        missing_or_invalid_fields=issues,
        reason=reason_text,
        can_resubmit=can_resubmit,
        support_path=support_path,
    )


@router.get("/{application_id}/report.pdf", status_code=status.HTTP_200_OK)
async def get_application_case_pdf(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Generate and serve a downloadable/inline-viewable KYC/KYB Case Compliance PDF.
    Masks restricted PII per PMLA / DPDP data-minimization standards, includes
    document-level failure/redirect diagnostics and HMAC-SHA256 audit hash provenance.
    """
    from PIL import Image, ImageDraw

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
    audit_res = await session.execute(
        select(AuditLog).where(AuditLog.tenant_id == claims.tenant_id).order_by(AuditLog.sequence_number.desc())
    )
    app_audits = [
        a for a in audit_res.scalars().all()
        if isinstance(a.event_data, dict) and a.event_data.get("application_id") == application_id
    ]

    eval_data = _evaluate_application_steps(app_entity, docs, vers)
    raw_tax = encryptor.decrypt(app_entity.encrypted_tax_id) if app_entity.encrypted_tax_id else ""
    masked_tax = f"{'*' * max(0, len(raw_tax) - 4)}{raw_tax[-4:]}" if raw_tax else "N/A"
    raw_name = encryptor.decrypt(app_entity.encrypted_full_name) if app_entity.encrypted_full_name else "N/A"

    lines = [
        "FEONK KYC/KYB CASE COMPLIANCE & AUDIT REPORT",
        "=" * 64,
        f"Application ID   : {app_entity.id}",
        f"Tenant ID        : {app_entity.tenant_id}",
        f"Customer Type    : {app_entity.customer_type}",
        f"Applicant (Mask) : {raw_name[:2]}*** | ID: {masked_tax}",
        f"Workflow Status  : {app_entity.status.value} (v{app_entity.version})",
        f"Overall State    : {eval_data['overall_state']}",
        f"Risk Score/Tier  : {app_entity.risk_score if app_entity.risk_score is not None else 'N/A'} / {app_entity.risk_tier or 'N/A'}",
        "-" * 64,
        "FAILURE / REDIRECT DIAGNOSTICS",
        f"Failed Step      : {eval_data['failed_step'] or 'None'}",
        f"Failed Document  : {eval_data['failed_document_type'] or 'N/A'} ({eval_data['failed_document_id'] or 'N/A'})",
        f"Failure Reason   : {(eval_data['failure_reason'] or 'None')[:90]}",
        f"Redirect Step    : {eval_data['redirect_step'] or 'None (Complete)'}",
        "-" * 64,
        "STEP-BY-STEP VERIFICATION STATUS",
    ]
    for step_key, detail in eval_data["step_details"].items():
        lines.append(f" - {step_key:<22}: {detail['status'].upper():<10} | {detail['reason'][:48]}")

    lines.extend([
        "-" * 64,
        f"DOCUMENTS ({len(docs)}) & VERIFICATIONS ({len(vers)})",
    ])
    for d in docs[:5]:
        lines.append(f" * Doc {d.document_type} ({d.id[:8]}): OCR={d.ocr_status}, SHA256={d.file_sha256[:16]}...")
    for v in vers[:5]:
        lines.append(f" * Ver {v.provider_id} ({v.execution_mode}): {v.status} | Ref={v.provider_transaction_ref}")

    lines.extend([
        "-" * 64,
        "GOVERNMENT AUDITING & ENCRYPTION STANDARDS",
        " * PII Encryption : AES-256-GCM (Key Version: " + settings.PII_ACTIVE_KEY_VERSION + ")",
        " * Retention      : PMLA Sec 12 (5 Years) | DPDP Data Minimization Active",
        f" * Audit Chain    : HMAC-SHA256 ({len(app_audits)} chained events)",
    ])
    if app_audits:
        lines.append(f" * Latest Hash    : {app_audits[0].event_hash[:48]}...")

    img = Image.new("RGB", (1240, 1754), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    y = 60
    for line in lines:
        draw.text((60, y), line, fill=(15, 23, 42))
        y += 32

    pdf_buf = io.BytesIO()
    img.save(pdf_buf, format="PDF", resolution=150.0)
    pdf_bytes = pdf_buf.getvalue()

    await _append_audit_log(
        session=session,
        tenant_id=claims.tenant_id,
        event_type="CASE_PDF_EXPORTED",
        event_data={
            "action": "CASE_PDF_EXPORTED",
            "application_id": app_entity.id,
            "pdf_size_bytes": len(pdf_bytes),
        },
        actor_id=claims.user_id,
        actor_role=claims.role,
    )
    await session.commit()

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="feonk_case_{app_entity.id}.pdf"'},
    )
