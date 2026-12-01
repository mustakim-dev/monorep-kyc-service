import base64
import hashlib
import hmac
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from services.api.src.core.database import get_db_session
from services.api.src.core.auth import UserClaims, require_permission
from services.api.src.models.entities import (
    Application,
    CustomerAddress,
    CustomerConsent,
    Document,
    VcipSession,
    Verification,
)
from services.api.src.config import settings
from services.api.src.core.providers import provider_registry
from services.api.src.core.security import encryptor
from services.api.src.core.storage import storage_service
from services.api.src.api.v1.applications import _append_audit_log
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


class BankAccountVerifyRequest(BaseModel):
    account_number: str = Field(..., min_length=6, max_length=18)
    ifsc: str = Field(..., min_length=11, max_length=11)
    account_holder_name: Optional[str] = Field(None, min_length=2, max_length=150)


class GstinVerifyRequest(BaseModel):
    gstin: str = Field(..., min_length=15, max_length=15)
    shop_name: Optional[str] = Field(None, min_length=2, max_length=150)


class ShopCpvRequest(BaseModel):
    shop_name: str = Field(..., min_length=2, max_length=150)
    postal_code: str = Field(..., min_length=6, max_length=6)
    geo_lat: float = Field(..., ge=-90.0, le=90.0)
    geo_lon: float = Field(..., ge=-180.0, le=180.0)
    cpv_officer_id: str = Field(..., min_length=2, max_length=64)
    physical_presence_confirmed: bool = True
    shop_photo_document_id: Optional[str] = None
    remarks: Optional[str] = Field(None, max_length=300)


@router.post("/verify/bank-account", status_code=status.HTTP_200_OK)
async def verify_retailer_bank_account(
    application_id: str,
    payload: BankAccountVerifyRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Verify settlement bank account via Penny-Drop & IFSC validation.
    Matches account holder name against encrypted applicant name and records
    Verification provenance + HMAC-SHA256 audit log (masked account only).
    """
    app_entity = await _get_application_for_tenant(application_id, claims.tenant_id, session)
    applicant_name = encryptor.decrypt(app_entity.encrypted_full_name) if app_entity.encrypted_full_name else ""

    provider = provider_registry.get_provider("BANK_PENNY_DROP")
    res = await provider.verify({
        "account_number": payload.account_number,
        "ifsc": payload.ifsc,
        "account_holder_name": payload.account_holder_name or applicant_name,
        "full_name": applicant_name,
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
        event_type="BANK_PENNY_DROP_VERIFIED" if res.is_valid else "BANK_PENNY_DROP_FAILED",
        event_data={
            "action": "BANK_PENNY_DROP",
            "application_id": application_id,
            "ifsc": payload.ifsc.upper(),
            "masked_account": res.raw_response.get("masked_account"),
            "status": res.status,
            "transaction_ref": res.provider_transaction_ref,
        },
        actor_id=claims.user_id,
        actor_role=claims.role,
    )
    await session.commit()
    return {
        "verification_id": ver.id,
        "application_id": application_id,
        "provider_id": ver.provider_id,
        "execution_mode": ver.execution_mode,
        "status": ver.status,
        "is_valid": res.is_valid,
        "details": res.raw_response,
    }


@router.post("/verify/gstin", status_code=status.HTTP_200_OK)
async def verify_retailer_gstin(
    application_id: str,
    payload: GstinVerifyRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Verify merchant 15-character GSTIN and cross-check embedded PAN against applicant PAN.
    """
    app_entity = await _get_application_for_tenant(application_id, claims.tenant_id, session)
    applicant_pan = encryptor.decrypt(app_entity.encrypted_tax_id) if app_entity.encrypted_tax_id else ""

    provider = provider_registry.get_provider("GSTIN")
    res = await provider.verify({
        "gstin": payload.gstin,
        "pan": applicant_pan,
        "shop_name": payload.shop_name or "RETAIL MERCHANT",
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
        event_type="GSTIN_VERIFIED" if res.is_valid else "GSTIN_VERIFICATION_FAILED",
        event_data={
            "action": "GSTIN_VERIFICATION",
            "application_id": application_id,
            "gstin": payload.gstin.upper(),
            "status": res.status,
            "transaction_ref": res.provider_transaction_ref,
        },
        actor_id=claims.user_id,
        actor_role=claims.role,
    )
    await session.commit()
    return {
        "verification_id": ver.id,
        "application_id": application_id,
        "provider_id": ver.provider_id,
        "execution_mode": ver.execution_mode,
        "status": ver.status,
        "is_valid": res.is_valid,
        "details": res.raw_response,
    }


@router.post("/verify/shop-cpv", status_code=status.HTTP_200_OK)
async def record_shop_cpv(
    application_id: str,
    payload: ShopCpvRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Record Geo-Tagged Shop Photo & Customer Physical Verification (CPV) for retailer onboarding.
    """
    await _get_application_for_tenant(application_id, claims.tenant_id, session)

    if not validate_pin_code(payload.postal_code):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid Indian PIN code for shop location.",
        )

    if payload.shop_photo_document_id:
        doc_res = await session.execute(
            select(Document).where(
                Document.id == payload.shop_photo_document_id,
                Document.application_id == application_id,
                Document.tenant_id == claims.tenant_id,
            )
        )
        if not doc_res.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Referenced shop_photo_document_id not found for this application.",
            )

    cpv_status = "SUCCESS" if payload.physical_presence_confirmed else "FAILED"
    cpv_payload = {
        "shop_name": payload.shop_name.strip(),
        "postal_code": payload.postal_code.strip(),
        "geo_lat": payload.geo_lat,
        "geo_lon": payload.geo_lon,
        "cpv_officer_id": payload.cpv_officer_id,
        "physical_presence_confirmed": payload.physical_presence_confirmed,
        "shop_photo_document_id": payload.shop_photo_document_id,
        "remarks": payload.remarks,
    }
    ver = Verification(
        tenant_id=claims.tenant_id,
        application_id=application_id,
        provider_id="SHOP_CPV",
        execution_mode="field_ops",
        provider_transaction_ref=f"cpv_{payload.cpv_officer_id}_{payload.postal_code}",
        status=cpv_status,
        response_payload=cpv_payload,
    )
    session.add(ver)
    await _append_audit_log(
        session=session,
        tenant_id=claims.tenant_id,
        event_type="SHOP_CPV_COMPLETED" if payload.physical_presence_confirmed else "SHOP_CPV_FAILED",
        event_data={
            "action": "SHOP_CPV",
            "application_id": application_id,
            "postal_code": payload.postal_code,
            "cpv_officer_id": payload.cpv_officer_id,
            "status": cpv_status,
        },
        actor_id=claims.user_id,
        actor_role=claims.role,
    )
    await session.commit()
    return {
        "verification_id": ver.id,
        "application_id": application_id,
        "provider_id": ver.provider_id,
        "status": ver.status,
        "physical_presence_confirmed": payload.physical_presence_confirmed,
        "details": cpv_payload,
    }


class FaceLivenessVerifyRequest(BaseModel):
    selfie_document_id: str
    reference_document_id: str
    liveness_passed: bool = True
    simulated_confidence: Optional[float] = Field(None, ge=0.0, le=1.0)


@router.post("/verify/face-liveness", status_code=status.HTTP_200_OK)
async def verify_selfie_face_match_and_liveness(
    application_id: str,
    payload: FaceLivenessVerifyRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Compare an uploaded selfie against an authorized reference ID document and verify liveness.
    Falls back to manual compliance review when liveness fails or confidence is below threshold.
    """
    await _get_application_for_tenant(application_id, claims.tenant_id, session)

    docs_res = await session.execute(
        select(Document).where(
            Document.id.in_([payload.selfie_document_id, payload.reference_document_id]),
            Document.application_id == application_id,
            Document.tenant_id == claims.tenant_id,
        )
    )
    docs_map = {d.id: d for d in docs_res.scalars().all()}
    selfie_doc = docs_map.get(payload.selfie_document_id)
    ref_doc = docs_map.get(payload.reference_document_id)

    if not selfie_doc or not ref_doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Both selfie_document_id and reference_document_id must exist on this application.",
        )
    if selfie_doc.ocr_status == "quarantined" or ref_doc.ocr_status == "quarantined":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Quarantined document cannot be used for face-match verification.",
        )

    selfie_bytes = storage_service.get_bytes(selfie_doc.storage_path) if selfie_doc.storage_path else None
    ref_bytes = storage_service.get_bytes(ref_doc.storage_path) if ref_doc.storage_path else None

    verify_input = {
        "selfie_sha256": selfie_doc.file_sha256,
        "reference_sha256": ref_doc.file_sha256,
        "liveness_passed": payload.liveness_passed,
        "selfie_b64": base64.b64encode(selfie_bytes).decode("ascii") if selfie_bytes else None,
        "reference_b64": base64.b64encode(ref_bytes).decode("ascii") if ref_bytes else None,
    }
    if payload.simulated_confidence is not None:
        verify_input["simulated_confidence"] = payload.simulated_confidence

    provider = provider_registry.get_provider("FACE_MATCH_LIVENESS")
    res = await provider.verify(verify_input)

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
        event_type="FACE_LIVENESS_VERIFIED" if res.is_valid else "FACE_LIVENESS_MANUAL_REVIEW",
        event_data={
            "action": "FACE_MATCH_LIVENESS",
            "application_id": application_id,
            "selfie_document_id": selfie_doc.id,
            "reference_document_id": ref_doc.id,
            "status": res.status,
            "confidence_score": res.confidence_score,
            "manual_review_fallback": not res.is_valid,
        },
        actor_id=claims.user_id,
        actor_role=claims.role,
    )
    await session.commit()
    return {
        "verification_id": ver.id,
        "application_id": application_id,
        "provider_id": ver.provider_id,
        "execution_mode": ver.execution_mode,
        "status": ver.status,
        "is_valid": res.is_valid,
        "confidence_score": res.confidence_score,
        "manual_review_fallback": not res.is_valid,
        "details": res.raw_response,
    }


@router.post("/webhooks/bank-verification", status_code=status.HTTP_200_OK)
async def bank_verification_webhook(
    application_id: str,
    request: Request,
    x_feonk_signature: Optional[str] = Header(None, alias="X-Feonk-Signature"),
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Receive async Penny-Drop webhook callbacks with HMAC-SHA256 signature verification.
    Updates matching Verification record and records HMAC-SHA256 AuditLog entry.
    """
    raw_body = await request.body()
    if x_feonk_signature:
        expected_sig = hmac.new(
            settings.AUDIT_HMAC_KEY.encode("utf-8"), raw_body, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(x_feonk_signature, expected_sig):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook HMAC signature.")
    elif settings.FEONK_ENV == "production":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing X-Feonk-Signature header.")

    payload = await request.json()
    tx_ref = payload.get("transaction_ref")
    new_status = str(payload.get("status", "SUCCESS")).upper()

    await _get_application_for_tenant(application_id, claims.tenant_id, session)
    if tx_ref:
        ver_res = await session.execute(
            select(Verification).where(
                Verification.application_id == application_id,
                Verification.tenant_id == claims.tenant_id,
                Verification.provider_transaction_ref == tx_ref,
            )
        )
        ver = ver_res.scalar_one_or_none()
        if ver:
            ver.status = new_status
            ver.response_payload = {**(ver.response_payload or {}), "webhook_update": payload}

    await _append_audit_log(
        session=session,
        tenant_id=claims.tenant_id,
        event_type="BANK_WEBHOOK_RECEIVED",
        event_data={
            "action": "BANK_WEBHOOK_RECEIVED",
            "application_id": application_id,
            "transaction_ref": tx_ref,
            "status": new_status,
        },
        actor_id="BANK_WEBHOOK",
        actor_role="SYSTEM",
    )
    await session.commit()
    return {"acknowledged": True, "application_id": application_id, "transaction_ref": tx_ref, "status": new_status}
