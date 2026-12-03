from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from services.api.src.core.database import get_db_session
from services.api.src.core.auth import UserClaims, require_permission
from services.api.src.core.security import encryptor
from services.api.src.models.entities import (
    Application,
    LegalEntity,
    EntityAuthorisedPerson,
    BeneficialOwner,
    EntityOwnershipLink,
    Verification,
)
from services.api.src.core.providers import provider_registry
from services.api.src.api.v1.applications import _append_audit_log
from services.api.src.kyb.enums import (
    EntityConstitution,
    ControlType,
    AuthorisedRole,
    DocumentType,
    DocumentPurpose,
)
from services.api.src.kyb.validators import (
    validate_pan_for_constitution,
    validate_gstin,
    validate_pan,
    is_document_eligible_for_purpose,
)
from services.api.src.kyb.bo_engine import (
    OwnershipEdge,
    BeneficialOwnershipEngine,
    BeneficialOwnerEvaluationResult,
)

router = APIRouter(prefix="/kyc/{application_id}/business", tags=["Business KYB & Beneficial Ownership"])


class BusinessProfileRequest(BaseModel):
    legal_name: str = Field(..., min_length=2, max_length=250)
    trade_name: Optional[str] = Field(None, max_length=250)
    constitution_type: EntityConstitution
    entity_pan: Optional[str] = None
    cin: Optional[str] = None
    llpin: Optional[str] = None
    gstin: Optional[str] = None
    udyam_number: Optional[str] = None
    date_of_incorporation: Optional[str] = None
    nature_of_business: str = Field(..., min_length=2, max_length=250)
    country_of_incorporation: str = Field(default="IN", min_length=2, max_length=2)


class AuthorisedPersonRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=250)
    role: AuthorisedRole
    pan: Optional[str] = None
    authority_document_ref: Optional[str] = None


class BeneficialOwnerRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=250)
    ownership_percentage: Optional[float] = Field(None, ge=0.0, le=100.0)
    voting_right_percentage: Optional[float] = Field(None, ge=0.0, le=100.0)
    control_type: ControlType
    is_direct_owner: bool = False
    is_indirect_owner: bool = False
    is_senior_managing_official: bool = False
    ownership_chain: Optional[List[str]] = None


class OwnershipGraphRequest(BaseModel):
    edges: List[OwnershipEdge]
    has_control_or_smo: bool = False


class DocumentPurposeCheckRequest(BaseModel):
    document_type: DocumentType
    purpose: DocumentPurpose


async def _get_application_for_tenant(
    application_id: str, tenant_id: str, session: AsyncSession
) -> Application:
    stmt = select(Application).where(
        Application.id == application_id,
        Application.tenant_id == tenant_id,
    )
    res = await session.execute(stmt)
    app_entity = res.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="KYC/KYB application not found for tenant.",
        )
    return app_entity


async def _get_entity_for_application(
    application_id: str, tenant_id: str, session: AsyncSession
) -> LegalEntity:
    stmt = select(LegalEntity).where(
        LegalEntity.application_id == application_id,
        LegalEntity.tenant_id == tenant_id,
    )
    res = await session.execute(stmt)
    entity = res.scalar_one_or_none()
    if not entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Business profile not registered for this application.",
        )
    return entity


@router.post("/profile", status_code=status.HTTP_201_CREATED)
async def create_business_profile(
    application_id: str,
    payload: BusinessProfileRequest,
    claims: UserClaims = Depends(require_permission("applications:create")),
    session: AsyncSession = Depends(get_db_session),
):
    await _get_application_for_tenant(application_id, claims.tenant_id, session)

    # Validate Entity PAN if supplied
    clean_pan = None
    if payload.entity_pan:
        clean_pan = payload.entity_pan.strip().upper()
        ok_pan, msg_pan = validate_pan_for_constitution(clean_pan, payload.constitution_type)
        if not ok_pan:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=msg_pan)

    # Validate GSTIN & embedded PAN consistency if supplied
    clean_gstin = None
    if payload.gstin:
        clean_gstin = payload.gstin.strip().upper()
        ok_gst, msg_gst = validate_gstin(clean_gstin, expected_pan=clean_pan)
        if not ok_gst:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=msg_gst)

    entity = LegalEntity(
        tenant_id=claims.tenant_id,
        application_id=application_id,
        legal_name=payload.legal_name.strip(),
        trade_name=payload.trade_name.strip() if payload.trade_name else None,
        constitution_type=payload.constitution_type.value,
        encrypted_entity_pan=encryptor.encrypt(clean_pan) if clean_pan else None,
        encrypted_cin=encryptor.encrypt(payload.cin.strip().upper()) if payload.cin else None,
        encrypted_llpin=encryptor.encrypt(payload.llpin.strip().upper()) if payload.llpin else None,
        encrypted_gstin=encryptor.encrypt(clean_gstin) if clean_gstin else None,
        encrypted_udyam_number=encryptor.encrypt(payload.udyam_number.strip().upper()) if payload.udyam_number else None,
        date_of_incorporation=payload.date_of_incorporation,
        nature_of_business=payload.nature_of_business.strip(),
        country_of_incorporation=payload.country_of_incorporation.upper(),
        entity_status="PROFILE_CAPTURED",
    )
    session.add(entity)
    await session.commit()
    await session.refresh(entity)

    return {
        "entity_id": entity.id,
        "application_id": application_id,
        "legal_name": entity.legal_name,
        "constitution_type": entity.constitution_type,
        "entity_status": entity.entity_status,
    }


@router.post("/authorised-persons", status_code=status.HTTP_201_CREATED)
async def add_authorised_person(
    application_id: str,
    payload: AuthorisedPersonRequest,
    claims: UserClaims = Depends(require_permission("applications:create")),
    session: AsyncSession = Depends(get_db_session),
):
    entity = await _get_entity_for_application(application_id, claims.tenant_id, session)

    clean_pan = None
    if payload.pan:
        clean_pan = payload.pan.strip().upper()
        if not validate_pan(clean_pan):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid PAN format for authorised person.",
            )

    person = EntityAuthorisedPerson(
        tenant_id=claims.tenant_id,
        entity_id=entity.id,
        full_name=payload.full_name.strip(),
        role=payload.role.value,
        encrypted_pan=encryptor.encrypt(clean_pan) if clean_pan else None,
        authority_document_ref=payload.authority_document_ref,
        verification_status="PENDING",
    )
    session.add(person)
    await session.commit()
    await session.refresh(person)

    return {
        "authorised_person_id": person.id,
        "entity_id": entity.id,
        "full_name": person.full_name,
        "role": person.role,
        "verification_status": person.verification_status,
    }


@router.post("/beneficial-owners", status_code=status.HTTP_201_CREATED)
async def add_beneficial_owner(
    application_id: str,
    payload: BeneficialOwnerRequest,
    claims: UserClaims = Depends(require_permission("applications:create")),
    session: AsyncSession = Depends(get_db_session),
):
    entity = await _get_entity_for_application(application_id, claims.tenant_id, session)

    bo = BeneficialOwner(
        tenant_id=claims.tenant_id,
        entity_id=entity.id,
        full_name=payload.full_name.strip(),
        ownership_percentage=payload.ownership_percentage,
        voting_right_percentage=payload.voting_right_percentage,
        control_type=payload.control_type.value,
        is_direct_owner=payload.is_direct_owner,
        is_indirect_owner=payload.is_indirect_owner,
        is_senior_managing_official=payload.is_senior_managing_official,
        ownership_chain=payload.ownership_chain,
        verification_status="PENDING",
    )
    session.add(bo)
    await session.commit()
    await session.refresh(bo)

    return {
        "beneficial_owner_id": bo.id,
        "entity_id": entity.id,
        "full_name": bo.full_name,
        "control_type": bo.control_type,
        "ownership_percentage": bo.ownership_percentage,
    }


@router.post("/ownership-graph", response_model=BeneficialOwnerEvaluationResult)
async def evaluate_ownership_graph(
    application_id: str,
    payload: OwnershipGraphRequest,
    claims: UserClaims = Depends(require_permission("applications:create")),
    session: AsyncSession = Depends(get_db_session),
):
    entity = await _get_entity_for_application(application_id, claims.tenant_id, session)

    for edge in payload.edges:
        link = EntityOwnershipLink(
            tenant_id=claims.tenant_id,
            root_entity_id=entity.id,
            owner_id=edge.owner_id,
            owner_name=edge.owner_name,
            owner_is_natural_person=edge.owner_is_natural_person,
            target_id=edge.target_id,
            ownership_percentage=edge.ownership_percentage,
        )
        session.add(link)
    await session.commit()

    return BeneficialOwnershipEngine.evaluate_ownership_graph(
        entity_id=entity.id,
        constitution=EntityConstitution(entity.constitution_type),
        edges=payload.edges,
        has_control_or_smo=payload.has_control_or_smo,
    )


@router.post("/validate-document-purpose")
async def check_document_purpose_eligibility(
    application_id: str,
    payload: DocumentPurposeCheckRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
):
    eligible, reason = is_document_eligible_for_purpose(payload.document_type, payload.purpose)
    if not eligible:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=reason)
    return {
        "eligible": True,
        "document_type": payload.document_type.value,
        "purpose": payload.purpose.value,
        "message": reason,
    }


class CinVerifyRequest(BaseModel):
    cin_or_llpin: str = Field(..., min_length=7, max_length=25)
    legal_name: Optional[str] = Field(None, min_length=2, max_length=200)


class UdyamVerifyRequest(BaseModel):
    udyam_number: str = Field(..., min_length=15, max_length=25)
    enterprise_name: Optional[str] = Field(None, min_length=2, max_length=200)


@router.post("/verify-cin", status_code=status.HTTP_200_OK)
async def verify_business_cin(
    application_id: str,
    payload: CinVerifyRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """Verify company CIN / LLPIN against MCA registry adapter and log provenance."""
    entity = await _get_entity_for_application(application_id, claims.tenant_id, session)
    provider = provider_registry.get_provider("MCA_CIN")
    res = await provider.verify({
        "cin": payload.cin_or_llpin,
        "legal_name": payload.legal_name or entity.legal_name,
    })
    ver = Verification(
        tenant_id=claims.tenant_id,
        application_id=application_id,
        provider_id=res.provider_id,
        execution_mode=res.execution_mode,
        provider_transaction_ref=res.provider_transaction_ref,
        status=res.status,
        response_payload=res.raw_response,
    )
    session.add(ver)
    await _append_audit_log(
        session=session,
        tenant_id=claims.tenant_id,
        event_type="MCA_CIN_VERIFIED" if res.is_valid else "MCA_CIN_FAILED",
        event_data={"action": "MCA_CIN", "application_id": application_id, "status": res.status},
        actor_id=claims.user_id,
        actor_role=claims.role,
    )
    await session.commit()
    return {"verification_id": ver.id, "provider_id": ver.provider_id, "status": ver.status, "is_valid": res.is_valid, "details": res.raw_response}


@router.post("/verify-udyam", status_code=status.HTTP_200_OK)
async def verify_business_udyam(
    application_id: str,
    payload: UdyamVerifyRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """Verify MSME / Udyam registration number for proprietors and retail merchants."""
    entity = await _get_entity_for_application(application_id, claims.tenant_id, session)
    provider = provider_registry.get_provider("UDYAM_MSME")
    res = await provider.verify({
        "udyam_number": payload.udyam_number,
        "enterprise_name": payload.enterprise_name or entity.legal_name,
    })
    ver = Verification(
        tenant_id=claims.tenant_id,
        application_id=application_id,
        provider_id=res.provider_id,
        execution_mode=res.execution_mode,
        provider_transaction_ref=res.provider_transaction_ref,
        status=res.status,
        response_payload=res.raw_response,
    )
    session.add(ver)
    await _append_audit_log(
        session=session,
        tenant_id=claims.tenant_id,
        event_type="UDYAM_VERIFIED" if res.is_valid else "UDYAM_FAILED",
        event_data={"action": "UDYAM_MSME", "application_id": application_id, "status": res.status},
        actor_id=claims.user_id,
        actor_role=claims.role,
    )
    await session.commit()
    return {"verification_id": ver.id, "provider_id": ver.provider_id, "status": ver.status, "is_valid": res.is_valid, "details": res.raw_response}
