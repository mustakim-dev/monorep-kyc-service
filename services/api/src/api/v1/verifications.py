from datetime import datetime
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from services.api.src.core.database import get_db_session
from services.api.src.models.entities import Application, Verification, Document, ApplicationStatus
from services.api.src.core.auth import get_current_user, UserClaims, require_permission
from services.api.src.core.providers import provider_registry, ProviderVerificationResponse
from services.api.src.core.security import encryptor
from services.api.src.core.outbox import outbox
from services.api.src.core.validation_rules import validation_engine

router = APIRouter(prefix="/applications/{application_id}/verifications", tags=["Provider Verifications"])

class TriggerVerificationRequest(BaseModel):
    document_type: str = Field(default="PAN", description="Verification type: PAN, AADHAAR, PASSPORT")

class VerificationResponse(BaseModel):
    id: str
    tenant_id: str
    application_id: str
    provider_id: str
    execution_mode: str
    provider_transaction_ref: Optional[str]
    status: str
    response_payload: Optional[Dict[str, Any]]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

@router.post("", response_model=VerificationResponse, status_code=status.HTTP_201_CREATED)
async def trigger_verification(
    application_id: str,
    request: TriggerVerificationRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session)
):
    """
    Execute pluggable external provider verification with circuit breaker protection,
    explicit mode ('live' | 'sandbox' | 'mock'), and atomic provenance logging.
    """
    stmt = select(Application).where(
        Application.id == application_id,
        Application.tenant_id == claims.tenant_id
    )
    res = await session.execute(stmt)
    app_entity = res.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")

    # Decrypt identity for provider
    decrypted_tax_id = encryptor.decrypt(app_entity.encrypted_tax_id)
    decrypted_name = encryptor.decrypt(app_entity.encrypted_full_name)

    identity_data = {
        "tax_id": decrypted_tax_id,
        "full_name": decrypted_name
    }

    provider = provider_registry.get_provider(request.document_type)
    provider_res: ProviderVerificationResponse = await provider.verify(identity_data)

    verif_entity = Verification(
        tenant_id=claims.tenant_id,
        application_id=app_entity.id,
        provider_id=provider_res.provider_id,
        execution_mode=provider_res.execution_mode,
        provider_transaction_ref=provider_res.provider_transaction_ref,
        status=provider_res.status,
        response_payload=provider_res.raw_response
    )
    session.add(verif_entity)

    # Persist outbox event
    await outbox.enqueue(
        session=session,
        tenant_id=claims.tenant_id,
        topic="kyc.verification.completed",
        payload={
            "application_id": app_entity.id,
            "provider_id": provider_res.provider_id,
            "status": provider_res.status,
            "transaction_ref": provider_res.provider_transaction_ref
        }
    )

    await session.commit()
    await session.refresh(verif_entity)
    return verif_entity

@router.get("", response_model=List[VerificationResponse])
async def list_verifications(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session)
):
    """
    List all verification records and evidence provenance for an application.
    """
    stmt = select(Verification).where(
        Verification.application_id == application_id,
        Verification.tenant_id == claims.tenant_id
    )
    res = await session.execute(stmt)
    return res.scalars().all()
