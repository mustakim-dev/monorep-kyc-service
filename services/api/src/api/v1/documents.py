import uuid
import hashlib
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from services.api.src.config import settings
from services.api.src.core.database import get_db_session
from services.api.src.models.entities import Application, Document, ApplicationStatus
from services.api.src.core.auth import get_current_user, UserClaims, require_permission
from services.api.src.core.storage import storage_service
from services.api.src.core.virus_scanner import virus_scanner
from services.api.src.core.ocr_engine import ocr_engine
from services.api.src.core.outbox import outbox
from services.api.src.core.forensics import forensics_engine
from services.api.src.core.security import encryptor
from services.api.src.api.v1.applications import _append_audit_log

router = APIRouter(prefix="/applications/{application_id}/documents", tags=["Document Pipeline"])

class PresignedUploadRequest(BaseModel):
    filename: str = Field(..., description="Original filename (e.g. pan_card.jpg)")
    document_type: str = Field(..., description="Document type: PAN, PASSPORT, AADHAAR, DRIVING_LICENSE, CORP_REG")

class PresignedUploadResponse(BaseModel):
    document_id: str
    application_id: str
    upload_url: str
    storage_path: str
    expires_in_seconds: int

class ConfirmUploadRequest(BaseModel):
    file_sha256: str = Field(..., min_length=64, max_length=64, description="Cryptographic SHA-256 hash of the uploaded document")
    file_size_bytes: int = Field(..., gt=0, description="Exact file size in bytes")
    mime_type: str = Field(..., description="MIME type e.g. image/jpeg, application/pdf")

class DocumentResponse(BaseModel):
    id: str
    application_id: str
    tenant_id: str
    document_type: str
    file_sha256: str
    storage_path: str
    file_size_bytes: int
    mime_type: str
    ocr_status: str
    ocr_confidence_score: Optional[int] = None
    ocr_model_version: Optional[str] = None
    ocr_extracted_data: Optional[Dict[str, Any]] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class PresignedDownloadResponse(BaseModel):
    document_id: str
    download_url: str
    expires_in_seconds: int

@router.post("/upload", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_real_document(
    application_id: str,
    file: UploadFile = File(..., description="Real document file (image or PDF)"),
    document_type: str = Form("PAN", description="Document type: PAN, AADHAAR, PASSPORT, etc."),
    claims: UserClaims = Depends(require_permission("documents:upload")),
    session: AsyncSession = Depends(get_db_session)
):
    """
    Direct real document upload (multipart/form-data).
    Computes real cryptographic SHA-256 hash, runs antivirus scan,
    persists bytes to tenant storage, registers DB record, and dispatches OCR.
    """
    stmt = select(Application).where(
        Application.id == application_id,
        Application.tenant_id == claims.tenant_id
    )
    res = await session.execute(stmt)
    app_entity = res.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Application '{application_id}' not found for tenant."
        )

    if app_entity.status in [ApplicationStatus.APPROVED, ApplicationStatus.REJECTED]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot upload documents to finalized application in status '{app_entity.status}'."
        )

    content = await file.read()
    if not content or len(content) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty."
        )

    file_sha256 = hashlib.sha256(content).hexdigest()
    mime_type = file.content_type or "application/octet-stream"
    file_size = len(content)

    is_clean, scan_message = virus_scanner.scan_file_metadata(
        file_sha256=file_sha256,
        mime_type=mime_type,
        size_bytes=file_size
    )

    doc_id = str(uuid.uuid4())
    object_key = storage_service.build_object_key(
        tenant_id=claims.tenant_id,
        application_id=application_id,
        document_id=doc_id,
        filename=file.filename or "document.jpg"
    )

    if not is_clean:
        doc_entity = Document(
            id=doc_id,
            tenant_id=claims.tenant_id,
            application_id=application_id,
            document_type=document_type,
            file_sha256=file_sha256,
            storage_path=object_key,
            file_size_bytes=file_size,
            mime_type=mime_type,
            ocr_status="quarantined"
        )
        session.add(doc_entity)
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Document security check failed: {scan_message}"
        )

    # Save real bytes to disk storage
    storage_service.save_bytes(object_key, content)

    # Decrypt applicant details for forensics correlation
    dec_tax_id = encryptor.decrypt(app_entity.encrypted_tax_id)
    dec_name = encryptor.decrypt(app_entity.encrypted_full_name)

    # Run Image Forensics & Tamper Analysis
    forensics = forensics_engine.analyze_image_bytes(
        image_bytes=content,
        filename=file.filename,
        expected_doc_type=document_type,
        pan_number=dec_tax_id,
        applicant_name=dec_name
    )

    ocr_status = "pending_dispatch"
    ocr_confidence = None
    ocr_model = None
    ocr_data = None

    # In sync_dev mode, execute OCR extraction inline so verification status updates immediately
    if settings.FEONK_EXECUTION_MODE == "sync_dev":
        ocr_res = ocr_engine.extract_from_bytes(document_type, content, filename=file.filename)
        ocr_status = "failed" if ocr_res.extraction_failed else "completed"
        ocr_model = ocr_res.model_version
        ocr_confidence = int(ocr_res.overall_confidence * 100)
        ocr_data = {k: v.model_dump() for k, v in ocr_res.fields.items()}
        ocr_data["_forensics"] = forensics.model_dump()

    # Persist document metadata
    doc_entity = Document(
        id=doc_id,
        tenant_id=claims.tenant_id,
        application_id=application_id,
        document_type=document_type,
        file_sha256=file_sha256,
        storage_path=object_key,
        file_size_bytes=file_size,
        mime_type=mime_type,
        ocr_status=ocr_status,
        ocr_confidence_score=ocr_confidence,
        ocr_model_version=ocr_model,
        ocr_extracted_data=ocr_data
    )
    session.add(doc_entity)

    # Enqueue OCR task in outbox
    await outbox.enqueue(
        session=session,
        tenant_id=claims.tenant_id,
        topic="kyc.document.ocr.requested",
        payload={
            "document_id": doc_entity.id,
            "application_id": application_id,
            "tenant_id": claims.tenant_id,
            "document_type": doc_entity.document_type,
            "file_sha256": doc_entity.file_sha256,
            "storage_path": doc_entity.storage_path
        }
    )

    await _append_audit_log(
        session=session,
        tenant_id=claims.tenant_id,
        event_type="DOCUMENT_UPLOAD_CONFIRMED",
        event_data={
            "action": "DOCUMENT_UPLOAD_CONFIRMED",
            "application_id": application_id,
            "document_id": doc_entity.id,
            "document_type": doc_entity.document_type,
            "file_sha256": doc_entity.file_sha256,
            "ocr_status": doc_entity.ocr_status,
        },
        actor_id=claims.user_id,
        actor_role=claims.role,
    )

    await session.commit()
    await session.refresh(doc_entity)
    return doc_entity

@router.post("/presigned-upload", response_model=PresignedUploadResponse, status_code=status.HTTP_201_CREATED)
async def request_presigned_upload(
    application_id: str,
    request: PresignedUploadRequest,
    claims: UserClaims = Depends(require_permission("documents:upload")),
    session: AsyncSession = Depends(get_db_session)
):
    """
    Request a secure, tenant-isolated presigned PUT upload URL.
    Enforces strict path prefix: tenants/{tenant_id}/applications/{app_id}/{doc_id}/{filename}
    """
    # Verify application exists and belongs to current tenant
    stmt = select(Application).where(
        Application.id == application_id,
        Application.tenant_id == claims.tenant_id
    )
    res = await session.execute(stmt)
    app_entity = res.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Application '{application_id}' not found for tenant."
        )

    if app_entity.status in [ApplicationStatus.APPROVED, ApplicationStatus.REJECTED]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot upload documents to finalized application in status '{app_entity.status}'."
        )

    doc_id = str(uuid.uuid4())
    object_key = storage_service.build_object_key(
        tenant_id=claims.tenant_id,
        application_id=application_id,
        document_id=doc_id,
        filename=request.filename
    )

    upload_url = storage_service.generate_presigned_url(
        method="PUT",
        object_key=object_key,
        expires_seconds=900
    )

    doc_entity = Document(
        id=doc_id,
        tenant_id=claims.tenant_id,
        application_id=application_id,
        document_type=request.document_type,
        file_sha256="PENDING_UPLOAD",
        storage_path=object_key,
        file_size_bytes=0,
        mime_type="application/octet-stream",
        ocr_status="pending_upload"
    )
    session.add(doc_entity)
    await session.commit()

    return PresignedUploadResponse(
        document_id=doc_id,
        application_id=application_id,
        upload_url=upload_url,
        storage_path=object_key,
        expires_in_seconds=900
    )

@router.post("/{document_id}/confirm", response_model=DocumentResponse)
async def confirm_document_upload(
    application_id: str,
    document_id: str,
    request: ConfirmUploadRequest,
    claims: UserClaims = Depends(require_permission("documents:upload")),
    session: AsyncSession = Depends(get_db_session)
):
    """
    Confirm document upload with cryptographic SHA-256 hash.
    Executes virus scanner stub and content authenticity check.
    Dispatches OCR processing task to Transactional Outbox (marked 'pending_dispatch' in lite profile).
    """
    stmt = select(Document).where(
        Document.id == document_id,
        Document.application_id == application_id,
        Document.tenant_id == claims.tenant_id
    )
    res = await session.execute(stmt)
    doc_entity = res.scalar_one_or_none()
    if not doc_entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{document_id}' not found for application and tenant."
        )

    # Virus scan and authenticity check
    is_clean, scan_message = virus_scanner.scan_file_metadata(
        file_sha256=request.file_sha256,
        mime_type=request.mime_type,
        size_bytes=request.file_size_bytes
    )

    if not is_clean:
        doc_entity.ocr_status = "quarantined"
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Document security check failed: {scan_message}"
        )

    # Update document metadata
    doc_entity.file_sha256 = request.file_sha256
    doc_entity.file_size_bytes = request.file_size_bytes
    doc_entity.mime_type = request.mime_type
    doc_entity.ocr_status = "pending_dispatch" # Explicit pending state

    # Dispatch OCR extraction task to Transactional Outbox
    await outbox.enqueue(
        session=session,
        tenant_id=claims.tenant_id,
        topic="kyc.document.ocr.requested",
        payload={
            "document_id": doc_entity.id,
            "application_id": application_id,
            "tenant_id": claims.tenant_id,
            "document_type": doc_entity.document_type,
            "file_sha256": doc_entity.file_sha256,
            "storage_path": doc_entity.storage_path
        }
    )

    await _append_audit_log(
        session=session,
        tenant_id=claims.tenant_id,
        event_type="DOCUMENT_UPLOAD_CONFIRMED",
        event_data={
            "action": "DOCUMENT_UPLOAD_CONFIRMED",
            "application_id": application_id,
            "document_id": doc_entity.id,
            "document_type": doc_entity.document_type,
            "file_sha256": doc_entity.file_sha256,
            "ocr_status": doc_entity.ocr_status,
        },
        actor_id=claims.user_id,
        actor_role=claims.role,
    )

    await session.commit()
    await session.refresh(doc_entity)
    return doc_entity

@router.get("/{document_id}/download", response_model=PresignedDownloadResponse)
async def request_presigned_download(
    application_id: str,
    document_id: str,
    claims: UserClaims = Depends(require_permission("documents:read")),
    session: AsyncSession = Depends(get_db_session)
):
    """
    Request a secure, time-limited presigned GET download URL.
    Strictly scoped to the document owner tenant.
    """
    stmt = select(Document).where(
        Document.id == document_id,
        Document.application_id == application_id,
        Document.tenant_id == claims.tenant_id
    )
    res = await session.execute(stmt)
    doc_entity = res.scalar_one_or_none()
    if not doc_entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{document_id}' not found for application and tenant."
        )

    download_url = storage_service.generate_presigned_url(
        method="GET",
        object_key=doc_entity.storage_path,
        expires_seconds=900
    )

    return PresignedDownloadResponse(
        document_id=doc_entity.id,
        download_url=download_url,
        expires_in_seconds=900
    )

@router.get("", response_model=List[DocumentResponse])
async def list_application_documents(
    application_id: str,
    claims: UserClaims = Depends(require_permission("documents:read")),
    session: AsyncSession = Depends(get_db_session)
):
    """
    List all uploaded documents for an application with their OCR extraction status and metadata.
    """
    stmt = (
        select(Document)
        .where(
            Document.application_id == application_id,
            Document.tenant_id == claims.tenant_id
        )
        .order_by(Document.created_at.asc())
    )
    res = await session.execute(stmt)
    return res.scalars().all()

@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document_details(
    application_id: str,
    document_id: str,
    claims: UserClaims = Depends(require_permission("documents:read")),
    session: AsyncSession = Depends(get_db_session)
):
    """
    Get detailed document metadata including OCR status, extracted fields, and confidence score.
    """
    stmt = select(Document).where(
        Document.id == document_id,
        Document.application_id == application_id,
        Document.tenant_id == claims.tenant_id
    )
    res = await session.execute(stmt)
    doc = res.scalar_one_or_none()
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{document_id}' not found."
        )
    return doc
