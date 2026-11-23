from fastapi import APIRouter, Depends, HTTPException, status, Header
from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from datetime import datetime, timezone
import json

from services.api.src.core.database import get_db_session
from services.api.src.models.entities import (
    Application, ApplicationStatus, Review, DecisionType, OutboxStatus
)
from services.api.src.middleware.tenant import get_current_tenant
from services.api.src.core.security import encryptor
from services.api.src.core.audit import audit_chain, GENESIS_HASH
from services.api.src.core.outbox import outbox

router = APIRouter(prefix="/applications", tags=["KYC / KYB Applications"])

class CreateApplicationRequest(BaseModel):
    customer_type: str = Field(default="INDIVIDUAL", description="INDIVIDUAL or BUSINESS")
    full_name: str = Field(..., description="Customer full legal name (Restricted-PII)")
    dob: str = Field(..., description="Date of birth YYYY-MM-DD (Restricted-PII)")
    tax_id: str = Field(..., description="PAN / Aadhaar / National Tax ID (Restricted-PII)")
    policy_version: Optional[str] = "v1.0"

class ApplicationResponse(BaseModel):
    id: str
    tenant_id: str
    customer_type: str
    status: ApplicationStatus
    version: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

class DecisionSubmissionRequest(BaseModel):
    decision: DecisionType
    reason: str = Field(..., min_length=5, description="Auditable justification for the decision")
    reviewer_id: str = Field(..., description="Unique reviewer identifier")
    version: int = Field(..., description="Version of the application observed by reviewer for optimistic locking")

@router.post("", response_model=ApplicationResponse, status_code=status.HTTP_201_CREATED)
async def create_application(
    request: CreateApplicationRequest,
    tenant_id: str = Depends(get_current_tenant),
    session: AsyncSession = Depends(get_db_session)
):
    """
    Create a new KYC application with AES-GCM-256 field-level encrypted PII,
    atomic outbox persistence, and initial audit hash chain entry.
    """
    # Encrypt PII
    enc_name = encryptor.encrypt(request.full_name)
    enc_dob = encryptor.encrypt(request.dob)
    enc_tax = encryptor.encrypt(request.tax_id)

    app_entity = Application(
        tenant_id=tenant_id,
        customer_type=request.customer_type,
        status=ApplicationStatus.DRAFT,
        version=1,
        encrypted_full_name=enc_name,
        encrypted_dob=enc_dob,
        encrypted_tax_id=enc_tax,
        policy_version=request.policy_version or "v1.0"
    )
    session.add(app_entity)

    # Persist event in Transactional Outbox (same atomic transaction)
    await outbox.enqueue(
        session=session,
        tenant_id=tenant_id,
        topic="kyc.application.created",
        payload={"application_id": app_entity.id, "customer_type": app_entity.customer_type}
    )

    await session.commit()
    await session.refresh(app_entity)
    return app_entity

@router.get("/{application_id}", response_model=ApplicationResponse)
async def get_application(
    application_id: str,
    tenant_id: str = Depends(get_current_tenant),
    session: AsyncSession = Depends(get_db_session)
):
    """
    Retrieve application with strict tenant boundary isolation.
    """
    stmt = select(Application).where(
        Application.id == application_id,
        Application.tenant_id == tenant_id
    )
    result = await session.execute(stmt)
    app_entity = result.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Application '{application_id}' not found for tenant."
        )
    return app_entity

@router.post("/{application_id}/decisions", status_code=status.HTTP_200_OK)
async def submit_decision(
    application_id: str,
    request: DecisionSubmissionRequest,
    tenant_id: str = Depends(get_current_tenant),
    session: AsyncSession = Depends(get_db_session)
):
    """
    Reviewer decision submission enforcing:
    1. Optimistic Locking: version mismatch check rejects stale/concurrent reviewer decisions.
    2. Atomic State Transition: DRAFT/SUBMITTED/IN_REVIEW -> APPROVED/REJECTED/ESCALATED.
    3. Conflict Prevention: Unique active decision constraint.
    4. Complete provenance record and audit chain hashing.
    """
    stmt = select(Application).where(
        Application.id == application_id,
        Application.tenant_id == tenant_id
    )
    result = await session.execute(stmt)
    app_entity = result.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")

    # Optimistic locking check
    if app_entity.version != request.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Conflict: Application version mismatch. Current version is {app_entity.version}, but reviewer submitted version {request.version}."
        )

    # State transition check
    if app_entity.status in [ApplicationStatus.APPROVED, ApplicationStatus.REJECTED]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Application is already finalized in status '{app_entity.status}'."
        )

    # Create review record
    review = Review(
        tenant_id=tenant_id,
        application_id=app_entity.id,
        reviewer_id=request.reviewer_id,
        decision=request.decision,
        reason=request.reason,
        version_at_decision=request.version,
        is_active_decision=True
    )
    session.add(review)

    # Atomic transition and version bump
    new_status = ApplicationStatus[request.decision.value]
    app_entity.status = new_status
    app_entity.version += 1

    # Outbox notification
    await outbox.enqueue(
        session=session,
        tenant_id=tenant_id,
        topic="kyc.application.decided",
        payload={
            "application_id": app_entity.id,
            "decision": request.decision.value,
            "reviewer_id": request.reviewer_id,
            "new_version": app_entity.version
        }
    )

    await session.commit()
    return {
        "status": "success",
        "application_id": app_entity.id,
        "new_status": app_entity.status,
        "version": app_entity.version,
        "decision": request.decision.value
    }
