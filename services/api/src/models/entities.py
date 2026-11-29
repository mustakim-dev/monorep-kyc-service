import enum
import uuid
from datetime import datetime, timezone
from sqlalchemy import (
    Column, String, Integer, DateTime, Boolean, JSON, Enum, ForeignKey, UniqueConstraint, Index, Text
)
from sqlalchemy.orm import relationship
from services.api.src.core.database import Base

def generate_uuid() -> str:
    return str(uuid.uuid4())

def utc_now() -> datetime:
    return datetime.now(timezone.utc)

class ApplicationStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    IN_REVIEW = "IN_REVIEW"
    PENDING_SECOND_APPROVAL = "PENDING_SECOND_APPROVAL" # Four-Eyes on HIGH risk / PEP
    SENIOR_REVIEW = "SENIOR_REVIEW" # Sent to senior reviewer
    REQUIRES_INFO = "REQUIRES_INFO" # Request more info from applicant
    SAMPLED_AUDIT = "SAMPLED_AUDIT" # 5-10% QA audit sample on auto-approvals
    APPROVED = "APPROVED" # Final approved
    REJECTED = "REJECTED" # Final rejected
    ESCALATED = "ESCALATED" # Escalated to compliance / fraud team

class OutboxStatus(str, enum.Enum):
    PENDING_DISPATCH = "pending_dispatch"
    DISPATCHED = "dispatched"
    FAILED = "failed"

class DecisionType(str, enum.Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    REQUEST_MORE_INFO = "REQUEST_MORE_INFO"
    ESCALATE = "ESCALATE"
    SEND_TO_SENIOR = "SEND_TO_SENIOR"

class Application(Base):
    __tablename__ = "applications"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    customer_type = Column(String(16), nullable=False, default="INDIVIDUAL") # INDIVIDUAL (KYC) or BUSINESS (KYB)
    status = Column(Enum(ApplicationStatus), nullable=False, default=ApplicationStatus.DRAFT)
    
    # Submitter identity for Separation of Duties (Submitter != Reviewer)
    submitter_id = Column(String(64), nullable=True)
    submitted_at = Column(DateTime(timezone=True), nullable=True)

    # Concurrency control: Optimistic locking
    version = Column(Integer, nullable=False, default=1)
    
    # Encrypted PII Fields (Stored as version:nonce:ciphertext)
    encrypted_full_name = Column(Text, nullable=True)
    encrypted_dob = Column(Text, nullable=True)
    encrypted_tax_id = Column(Text, nullable=True) # PAN / Aadhaar / SSN
    encrypted_phone_number = Column(Text, nullable=True) # Mobile phone (Restricted-PII)
    encrypted_email = Column(Text, nullable=True) # Email address (Restricted-PII)
    
    # Risk & Compliance Signals
    risk_score = Column(Integer, nullable=True)
    risk_tier = Column(String(16), nullable=True) # "LOW" | "MEDIUM" | "HIGH"
    is_pep_or_sanctioned = Column(Boolean, default=False, nullable=False)
    policy_version = Column(String(32), nullable=False, default="v1.0")

    # Four-Eyes Dual Approval Tracking
    first_approver_id = Column(String(64), nullable=True)
    first_approved_at = Column(DateTime(timezone=True), nullable=True)

    # Auto-Approval Sampling (5-10% Quality Audit)
    is_auto_approval_sample = Column(Boolean, default=False, nullable=False)
    
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    documents = relationship("Document", back_populates="application", cascade="all, delete-orphan")
    verifications = relationship("Verification", back_populates="application", cascade="all, delete-orphan")
    reviews = relationship("Review", back_populates="application", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_applications_tenant_status", "tenant_id", "status"),
    )

class Document(Base):
    __tablename__ = "documents"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    application_id = Column(String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False)
    document_type = Column(String(32), nullable=False) # PAN, PASSPORT, AADHAAR, CORP_REG
    
    # Evidence & Provenance
    file_sha256 = Column(String(64), nullable=False)
    storage_path = Column(String(255), nullable=False)
    file_size_bytes = Column(Integer, nullable=False)
    mime_type = Column(String(64), nullable=False)
    
    ocr_status = Column(String(32), default="pending_dispatch", nullable=False)
    ocr_model_version = Column(String(64), nullable=True)
    ocr_extracted_data = Column(JSON, nullable=True)
    ocr_confidence_score = Column(Integer, nullable=True) # 0 - 100
    
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    application = relationship("Application", back_populates="documents")

class Verification(Base):
    __tablename__ = "verifications"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    application_id = Column(String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False)
    
    provider_id = Column(String(64), nullable=False)
    execution_mode = Column(String(16), nullable=False, default="mock") # live | sandbox | mock
    provider_transaction_ref = Column(String(128), nullable=True)
    status = Column(String(32), nullable=False) # SUCCESS, FAILED, TIMEOUT
    response_payload = Column(JSON, nullable=True)
    
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    application = relationship("Application", back_populates="verifications")

class Review(Base):
    __tablename__ = "reviews"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    application_id = Column(String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False)
    
    reviewer_id = Column(String(64), nullable=False)
    decision = Column(Enum(DecisionType), nullable=False)
    reason = Column(Text, nullable=False)
    reviewer_ip = Column(String(45), nullable=True)
    version_at_decision = Column(Integer, nullable=False)
    
    # Risk Override Tracking
    system_risk_tier = Column(String(16), nullable=True)
    reviewer_risk_tier = Column(String(16), nullable=True)
    is_override = Column(Boolean, default=False, nullable=False)
    override_reason = Column(Text, nullable=True)

    is_active_decision = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    application = relationship("Application", back_populates="reviews")

    __table_args__ = (
        Index("ix_reviews_application_id", "application_id"),
    )

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    sequence_number = Column(Integer, nullable=False)
    event_type = Column(String(64), nullable=False)
    event_data = Column(JSON, nullable=False)
    actor_id = Column(String(64), nullable=False)
    actor_role = Column(String(32), nullable=False)
    
    # Tamper-evident cryptographic hash chain
    prev_hash = Column(String(64), nullable=False)
    event_hash = Column(String(64), nullable=False)
    checkpoint_signature = Column(String(64), nullable=True)
    
    timestamp = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "sequence_number", name="uq_tenant_sequence"),
        Index("ix_audit_hash", "tenant_id", "event_hash"),
    )

class OutboxMessage(Base):
    __tablename__ = "outbox_messages"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    topic = Column(String(128), nullable=False)
    payload = Column(JSON, nullable=False)
    status = Column(Enum(OutboxStatus), default=OutboxStatus.PENDING_DISPATCH, nullable=False)
    retry_count = Column(Integer, default=0, nullable=False)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    dispatched_at = Column(DateTime(timezone=True), nullable=True)
