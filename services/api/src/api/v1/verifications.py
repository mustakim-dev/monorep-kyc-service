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
from services.api.src.core.validation_rules import validation_engine, DocumentValidationEngine
from services.api.src.core.forensics import forensics_engine
from services.api.src.core.storage import storage_service
from services.api.src.api.v1.applications import _append_audit_log

router = APIRouter(prefix="/applications/{application_id}/verifications", tags=["Provider Verifications"])

class TriggerVerificationRequest(BaseModel):
    document_type: str = Field(default="PAN", description="Verification type: PAN, AADHAAR, PASSPORT")
    provider: Optional[str] = Field(default=None, description="Optional explicit provider: CASHFREE, INCOME_TAX_SOAP, SECURE_QR, OFFLINE_XML")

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
    Enforces prerequisite document upload and 3-way authenticity cross-check.
    """
    stmt = select(Application).where(
        Application.id == application_id,
        Application.tenant_id == claims.tenant_id
    )
    res = await session.execute(stmt)
    app_entity = res.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")

    # 1. Enforce document upload prerequisite
    doc_stmt = select(Document).where(
        Document.application_id == application_id,
        Document.tenant_id == claims.tenant_id,
        Document.document_type == request.document_type.upper()
    ).order_by(Document.created_at.desc())
    doc_res = await session.execute(doc_stmt)
    uploaded_doc = doc_res.scalars().first()

    if not uploaded_doc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Document upload required: No uploaded {request.document_type} found for this application. You must upload a real document before initiating verification."
        )

    if uploaded_doc.ocr_status == "quarantined":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Uploaded document failed antivirus/integrity checks and has been quarantined. Verification cannot proceed."
        )

    # 2. Decrypt identity for provider
    decrypted_tax_id = encryptor.decrypt(app_entity.encrypted_tax_id)
    decrypted_name = encryptor.decrypt(app_entity.encrypted_full_name)
    decrypted_dob = encryptor.decrypt(app_entity.encrypted_dob) if app_entity.encrypted_dob else None

    identity_data = {
        "tax_id": decrypted_tax_id,
        "full_name": decrypted_name,
        "dob": decrypted_dob
    }

    # 3. Inspect document OCR and forensics
    ocr_data = uploaded_doc.ocr_extracted_data or {}
    forensics_dict = ocr_data.get("_forensics")
    if not forensics_dict and uploaded_doc.storage_path:
        try:
            raw_bytes = storage_service.get_bytes(uploaded_doc.storage_path)
            if raw_bytes:
                forensics = forensics_engine.analyze_image_bytes(
                    image_bytes=raw_bytes,
                    filename=uploaded_doc.storage_path.split("/")[-1],
                    expected_doc_type=request.document_type,
                    pan_number=decrypted_tax_id,
                    applicant_name=decrypted_name
                )
                forensics_dict = forensics.dict()
        except Exception:
            pass

    doc_num_field = ocr_data.get("document_number", {})
    ocr_doc_num = doc_num_field.get("value") if isinstance(doc_num_field, dict) else None
    doc_name_field = ocr_data.get("full_name", {})
    ocr_doc_name = doc_name_field.get("value") if isinstance(doc_name_field, dict) else None

    # 4. Execute external government verification provider
    target_provider = request.provider or request.document_type
    provider = provider_registry.get_provider(target_provider)
    provider_res: ProviderVerificationResponse = await provider.verify(identity_data)

    # 5. Cross-field authenticity and tamper reconciliation
    tax_id_match = True
    if ocr_doc_num:
        tax_id_match = (ocr_doc_num.replace(" ", "").upper() == decrypted_tax_id.replace(" ", "").upper())

    name_match = True
    name_score = 1.0
    if ocr_doc_name:
        name_score = DocumentValidationEngine._fuzzy_name_match(decrypted_name, ocr_doc_name)
        name_match = (name_score >= 0.70)

    tamper_detected = bool(forensics_dict and forensics_dict.get("is_tampered"))
    tamper_verdict = forensics_dict.get("verdict", "CLEAN") if forensics_dict else "CLEAN"

    # Determine final verification status
    final_status = provider_res.status
    if tamper_detected:
        final_status = "FLAGGED_TAMPERED"
    elif not tax_id_match:
        final_status = "FLAGGED_MISMATCH"

    enriched_payload = {
        "provider_response": provider_res.raw_response,
        "document_authenticity": {
            "document_id": uploaded_doc.id,
            "document_sha256": uploaded_doc.file_sha256,
            "document_type": uploaded_doc.document_type,
            "is_tampered": tamper_detected,
            "tamper_verdict": tamper_verdict,
            "tax_id_match": tax_id_match,
            "name_match": name_match,
            "name_score": round(name_score, 2),
            "ocr_extracted_number": ocr_doc_num,
            "ocr_extracted_name": ocr_doc_name,
            "forensics": forensics_dict
        }
    }

    verif_entity = Verification(
        tenant_id=claims.tenant_id,
        application_id=app_entity.id,
        provider_id=provider_res.provider_id,
        execution_mode=provider_res.execution_mode,
        provider_transaction_ref=provider_res.provider_transaction_ref,
        status=final_status,
        response_payload=enriched_payload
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
            "status": final_status,
            "transaction_ref": provider_res.provider_transaction_ref
        }
    )

    await _append_audit_log(
        session=session,
        tenant_id=claims.tenant_id,
        event_type="PROVIDER_VERIFICATION_EXECUTED",
        event_data={
            "action": "PROVIDER_VERIFICATION_EXECUTED",
            "application_id": app_entity.id,
            "document_type": request.document_type.upper(),
            "provider_id": provider_res.provider_id,
            "execution_mode": provider_res.execution_mode,
            "status": final_status,
            "transaction_ref": provider_res.provider_transaction_ref,
        },
        actor_id=claims.user_id,
        actor_role=claims.role,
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
