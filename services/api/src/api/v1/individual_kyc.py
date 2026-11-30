from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from services.api.src.core.database import get_db_session
from services.api.src.core.auth import UserClaims, require_permission
from services.api.src.models.entities import (
    Application,
    CustomerAddress,
    CustomerConsent,
    VcipSession,
)
from services.api.src.kyb.enums import AddressType, VcipStatus
from services.api.src.kyb.validators import validate_pin_code

router = APIRouter(prefix="/kyc/{application_id}", tags=["Individual KYC, Consents, CKYCR & V-CIP"])


class AddressCreateRequest(BaseModel):
    address_type: AddressType
    address_line_1: str = Field(..., min_length=3, max_length=200)
    address_line_2: Optional[str] = Field(None, max_length=200)
    landmark: Optional[str] = Field(None, max_length=150)
    city: str = Field(..., min_length=2, max_length=100)
    district: Optional[str] = Field(None, max_length=100)
    state_code: str = Field(..., min_length=2, max_length=10)
    postal_code: str = Field(..., min_length=4, max_length=10)
    country_code: str = Field(default="IN", min_length=2, max_length=2)
    proof_document_id: Optional[str] = None


class ConsentCaptureRequest(BaseModel):
    purpose: str = Field(..., min_length=3, max_length=100, description="e.g. CKYCR_RETRIEVAL, KYC_IDENTITY_VERIFICATION")
    notice_version: str = Field(..., min_length=1, max_length=50)
    consent_status: bool = True


class CkycrRequest(BaseModel):
    ckyc_identifier: Optional[str] = Field(None, description="14-digit CKYC number if known")
    pan_or_id: Optional[str] = None


class VcipStartRequest(BaseModel):
    officer_id: str = Field(..., min_length=2, max_length=64)
    geo_lat: Optional[float] = Field(None, ge=-90.0, le=90.0)
    geo_lon: Optional[float] = Field(None, ge=-180.0, le=180.0)


class VcipCompleteRequest(BaseModel):
    session_id: str
    liveness_passed: bool
    in_india: bool = True
    recording_reference: str = Field(..., min_length=3, max_length=255)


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
            detail="KYC application not found for tenant.",
        )
    return app_entity


@router.post("/individual/address", status_code=status.HTTP_201_CREATED)
async def add_customer_address(
    application_id: str,
    payload: AddressCreateRequest,
    claims: UserClaims = Depends(require_permission("applications:create")),
    session: AsyncSession = Depends(get_db_session),
):
    await _get_application_for_tenant(application_id, claims.tenant_id, session)

    if payload.country_code.upper() == "IN" and not validate_pin_code(payload.postal_code):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid Indian PIN code. Expected 6 digits not starting with 0.",
        )

    addr = CustomerAddress(
        tenant_id=claims.tenant_id,
        application_id=application_id,
        address_type=payload.address_type.value,
        address_line_1=payload.address_line_1.strip(),
        address_line_2=payload.address_line_2.strip() if payload.address_line_2 else None,
        landmark=payload.landmark.strip() if payload.landmark else None,
        city=payload.city.strip(),
        district=payload.district.strip() if payload.district else None,
        state_code=payload.state_code.strip().upper(),
        postal_code=payload.postal_code.strip(),
        country_code=payload.country_code.upper(),
        proof_document_id=payload.proof_document_id,
        verification_status="PENDING",
    )
    session.add(addr)
    await session.commit()
    await session.refresh(addr)

    return {
        "address_id": addr.id,
        "application_id": application_id,
        "address_type": addr.address_type,
        "postal_code": addr.postal_code,
        "verification_status": addr.verification_status,
    }


@router.post("/consents", status_code=status.HTTP_201_CREATED)
async def capture_consent(
    application_id: str,
    payload: ConsentCaptureRequest,
    claims: UserClaims = Depends(require_permission("applications:create")),
    session: AsyncSession = Depends(get_db_session),
):
    await _get_application_for_tenant(application_id, claims.tenant_id, session)

    consent = CustomerConsent(
        tenant_id=claims.tenant_id,
        application_id=application_id,
        purpose=payload.purpose.strip().upper(),
        notice_version=payload.notice_version.strip(),
        consent_status=payload.consent_status,
    )
    session.add(consent)
    await session.commit()
    await session.refresh(consent)

    return {
        "consent_id": consent.id,
        "application_id": application_id,
        "purpose": consent.purpose,
        "notice_version": consent.notice_version,
        "consent_status": consent.consent_status,
        "captured_at": consent.captured_at,
    }


@router.post("/consents/{consent_id}/withdraw", status_code=status.HTTP_200_OK)
async def withdraw_consent(
    application_id: str,
    consent_id: str,
    claims: UserClaims = Depends(require_permission("applications:create")),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = select(CustomerConsent).where(
        CustomerConsent.id == consent_id,
        CustomerConsent.application_id == application_id,
        CustomerConsent.tenant_id == claims.tenant_id,
    )
    res = await session.execute(stmt)
    consent = res.scalar_one_or_none()
    if not consent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consent record not found.")

    consent.consent_status = False
    consent.withdrawn_at = datetime.now(timezone.utc)
    await session.commit()

    return {
        "consent_id": consent.id,
        "purpose": consent.purpose,
        "consent_status": False,
        "withdrawn_at": consent.withdrawn_at,
        "note": "Consent withdrawn. Legally mandated PMLA KYC records remain retained per regulatory policy.",
    }


@router.post("/verify/ckyc", status_code=status.HTTP_200_OK)
async def verify_ckyc_with_consent(
    application_id: str,
    payload: CkycrRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Consent-gated CKYCR retrieval (IND-008 / IND-009).
    Strictly blocks retrieval if active CKYCR_RETRIEVAL consent is missing or withdrawn.
    """
    await _get_application_for_tenant(application_id, claims.tenant_id, session)

    c_stmt = select(CustomerConsent).where(
        CustomerConsent.application_id == application_id,
        CustomerConsent.tenant_id == claims.tenant_id,
        CustomerConsent.purpose == "CKYCR_RETRIEVAL",
        CustomerConsent.consent_status.is_(True),
        CustomerConsent.withdrawn_at.is_(None),
    )
    c_res = await session.execute(c_stmt)
    active_consent = c_res.scalars().first()
    if not active_consent:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active 'CKYCR_RETRIEVAL' customer consent is required before querying CKYCR.",
        )

    return {
        "status": "CKYCR_RECORD_RETRIEVED",
        "application_id": application_id,
        "ckyc_reference": payload.ckyc_identifier or "CKYC-SANDBOX-10002938471234",
        "consent_id": active_consent.id,
        "mode": "sandbox",
    }


@router.post("/verify/vcip/start", status_code=status.HTTP_201_CREATED)
async def start_vcip_session(
    application_id: str,
    payload: VcipStartRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    await _get_application_for_tenant(application_id, claims.tenant_id, session)

    vcip = VcipSession(
        tenant_id=claims.tenant_id,
        application_id=application_id,
        officer_id=payload.officer_id,
        geo_lat=payload.geo_lat,
        geo_lon=payload.geo_lon,
        status=VcipStatus.INITIATED.value,
    )
    session.add(vcip)
    await session.commit()
    await session.refresh(vcip)

    return {
        "session_id": vcip.id,
        "application_id": application_id,
        "officer_id": vcip.officer_id,
        "status": vcip.status,
    }


@router.post("/verify/vcip/complete", status_code=status.HTTP_200_OK)
async def complete_vcip_session(
    application_id: str,
    payload: VcipCompleteRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = select(VcipSession).where(
        VcipSession.id == payload.session_id,
        VcipSession.application_id == application_id,
        VcipSession.tenant_id == claims.tenant_id,
    )
    res = await session.execute(stmt)
    vcip = res.scalar_one_or_none()
    if not vcip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="V-CIP session not found.")

    vcip.liveness_passed = payload.liveness_passed
    vcip.in_india = payload.in_india
    vcip.recording_reference = payload.recording_reference
    vcip.completed_at = datetime.now(timezone.utc)

    if not payload.liveness_passed or not payload.in_india:
        vcip.status = VcipStatus.ESCALATED.value
    else:
        vcip.status = VcipStatus.COMPLETED.value

    await session.commit()
    return {
        "session_id": vcip.id,
        "status": vcip.status,
        "liveness_passed": vcip.liveness_passed,
        "in_india": vcip.in_india,
        "escalated": vcip.status == VcipStatus.ESCALATED.value,
    }
