import enum
import uuid
from datetime import datetime, timezone
from sqlalchemy import (
    Column, String, Integer, Float, DateTime, Boolean, JSON, Enum, ForeignKey, UniqueConstraint, Index, Text, Numeric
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


class FraudAssessment(Base):
    __tablename__ = "fraud_assessments"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    transaction_id = Column(String(128), nullable=False, index=True)
    fraud_score = Column(Float, nullable=False)
    risk_level = Column(String(16), nullable=False, index=True)
    model_version = Column(String(32), nullable=False)
    status = Column(String(32), nullable=False, default="COMPLETED")
    risk_factors = Column(JSON, nullable=True)
    features_snapshot = Column(JSON, nullable=True)
    latency_ms = Column(Float, nullable=True)
    analyst_label = Column(String(32), nullable=True) # TRUE_POSITIVE | FALSE_POSITIVE | UNCERTAIN
    analyst_feedback_notes = Column(Text, nullable=True)
    feedback_by = Column(String(64), nullable=True)
    feedback_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        Index("ix_fraud_tenant_txn", "tenant_id", "transaction_id"),
    )


class LegalEntity(Base):
    __tablename__ = "legal_entities"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    application_id = Column(String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, unique=True)
    legal_name = Column(String(250), nullable=False)
    trade_name = Column(String(250), nullable=True)
    constitution_type = Column(String(50), nullable=False)
    encrypted_entity_pan = Column(Text, nullable=True)
    encrypted_cin = Column(Text, nullable=True)
    encrypted_llpin = Column(Text, nullable=True)
    encrypted_gstin = Column(Text, nullable=True)
    encrypted_udyam_number = Column(Text, nullable=True)
    date_of_incorporation = Column(String(16), nullable=True)
    nature_of_business = Column(String(250), nullable=False)
    country_of_incorporation = Column(String(2), nullable=False, default="IN")
    entity_status = Column(String(32), nullable=False, default="PENDING")
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    authorised_persons = relationship("EntityAuthorisedPerson", back_populates="entity", cascade="all, delete-orphan")
    beneficial_owners = relationship("BeneficialOwner", back_populates="entity", cascade="all, delete-orphan")


class EntityAuthorisedPerson(Base):
    __tablename__ = "entity_authorised_persons"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    entity_id = Column(String(36), ForeignKey("legal_entities.id", ondelete="CASCADE"), nullable=False)
    full_name = Column(String(250), nullable=False)
    role = Column(String(40), nullable=False)  # DIRECTOR, PARTNER, TRUSTEE, KARTA, AUTHORISED_SIGNATORY
    encrypted_pan = Column(Text, nullable=True)
    authority_document_ref = Column(String(128), nullable=True)
    verification_status = Column(String(32), nullable=False, default="PENDING")
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    entity = relationship("LegalEntity", back_populates="authorised_persons")


class BeneficialOwner(Base):
    __tablename__ = "beneficial_owners"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    entity_id = Column(String(36), ForeignKey("legal_entities.id", ondelete="CASCADE"), nullable=False, index=True)
    full_name = Column(String(250), nullable=False)
    ownership_percentage = Column(Float, nullable=True)
    voting_right_percentage = Column(Float, nullable=True)
    control_type = Column(String(40), nullable=False)
    is_direct_owner = Column(Boolean, default=False, nullable=False)
    is_indirect_owner = Column(Boolean, default=False, nullable=False)
    is_senior_managing_official = Column(Boolean, default=False, nullable=False)
    ownership_chain = Column(JSON, nullable=True)
    verification_status = Column(String(32), nullable=False, default="PENDING")
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    entity = relationship("LegalEntity", back_populates="beneficial_owners")


class EntityOwnershipLink(Base):
    __tablename__ = "entity_ownership_links"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    root_entity_id = Column(String(36), ForeignKey("legal_entities.id", ondelete="CASCADE"), nullable=False, index=True)
    owner_id = Column(String(64), nullable=False)
    owner_name = Column(String(250), nullable=False)
    owner_is_natural_person = Column(Boolean, default=True, nullable=False)
    target_id = Column(String(64), nullable=False)
    ownership_percentage = Column(Float, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class CustomerAddress(Base):
    __tablename__ = "customer_addresses"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    application_id = Column(String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True)
    address_type = Column(String(30), nullable=False)
    address_line_1 = Column(String(200), nullable=False)
    address_line_2 = Column(String(200), nullable=True)
    landmark = Column(String(150), nullable=True)
    city = Column(String(100), nullable=False)
    district = Column(String(100), nullable=True)
    state_code = Column(String(10), nullable=False)
    postal_code = Column(String(10), nullable=False)
    country_code = Column(String(2), nullable=False, default="IN")
    proof_document_id = Column(String(36), nullable=True)
    verification_status = Column(String(30), nullable=False, default="PENDING")
    verified_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class CustomerConsent(Base):
    __tablename__ = "customer_consents"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    application_id = Column(String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True)
    purpose = Column(String(100), nullable=False)
    notice_version = Column(String(50), nullable=False)
    consent_status = Column(Boolean, nullable=False, default=True)
    captured_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    withdrawn_at = Column(DateTime(timezone=True), nullable=True)


class VcipSession(Base):
    __tablename__ = "v_cip_sessions"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    application_id = Column(String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True)
    officer_id = Column(String(64), nullable=False)
    liveness_passed = Column(Boolean, nullable=True)
    geo_lat = Column(Float, nullable=True)
    geo_lon = Column(Float, nullable=True)
    in_india = Column(Boolean, nullable=True)
    recording_reference = Column(String(255), nullable=True)
    status = Column(String(32), nullable=False, default="INITIATED")
    started_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)


class ScreeningCase(Base):
    __tablename__ = "screening_cases"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    application_id = Column(String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True)
    screening_status = Column(String(32), nullable=False, default="PENDING")
    list_version = Column(String(64), nullable=False, default="UN-OFAC-UAPA-2026.11")
    provider_name = Column(String(64), nullable=False, default="FEONK_AML_SANDBOX")
    screened_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    matches = relationship("ScreeningMatch", back_populates="case", cascade="all, delete-orphan")


class ScreeningMatch(Base):
    __tablename__ = "screening_matches"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    case_id = Column(String(36), ForeignKey("screening_cases.id", ondelete="CASCADE"), nullable=False, index=True)
    list_source = Column(String(64), nullable=False)
    matched_name = Column(String(250), nullable=False)
    match_score = Column(Float, nullable=False)
    disposition = Column(String(32), nullable=False, default="UNRESOLVED")
    disposition_reason = Column(Text, nullable=True)
    resolved_by = Column(String(64), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)

    case = relationship("ScreeningCase", back_populates="matches")


class PeriodicKycReview(Base):
    __tablename__ = "periodic_kyc_reviews"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    application_id = Column(String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True)
    risk_category = Column(String(16), nullable=False)  # HIGH, MEDIUM, LOW
    interval_years = Column(Integer, nullable=False)    # 2, 8, or 10 per RBI rules
    last_kyc_updated_at = Column(DateTime(timezone=True), nullable=False)
    next_kyc_due_at = Column(DateTime(timezone=True), nullable=False)
    review_status = Column(String(32), nullable=False, default="SCHEDULED")
    advance_notice_count = Column(Integer, nullable=False, default=0)
    reminder_count = Column(Integer, nullable=False, default=0)
    last_notice_at = Column(DateTime(timezone=True), nullable=True)
    last_reminder_at = Column(DateTime(timezone=True), nullable=True)
    review_completed_at = Column(DateTime(timezone=True), nullable=True)
    reviewed_by = Column(String(64), nullable=True)
    policy_version = Column(String(32), nullable=False, default="RBI-KYC-2026.1")
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class ApiKey(Base):
    __tablename__ = "api_keys"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    key_prefix = Column(String(32), nullable=False, index=True)
    key_hash = Column(String(64), nullable=False, unique=True)
    role = Column(String(32), nullable=False, default="API_CLIENT")
    is_active = Column(Boolean, nullable=False, default=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class Tenant(Base):
    __tablename__ = "tenants"

    id = Column(String(64), primary_key=True)
    name = Column(String(200), nullable=False)
    jurisdiction_code = Column(String(8), nullable=False, default="IN")
    policy_version = Column(String(32), nullable=False, default="RBI-KYC-2026.1")
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class WebhookEndpoint(Base):
    __tablename__ = "webhook_endpoints"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    url = Column(String(500), nullable=False)
    event_types = Column(JSON, nullable=False)
    encrypted_signing_secret = Column(Text, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    endpoint_id = Column(String(36), ForeignKey("webhook_endpoints.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = Column(String(64), nullable=False)
    payload = Column(JSON, nullable=False)
    status = Column(String(32), nullable=False, default="PENDING") # PENDING | DELIVERED | FAILED
    http_status = Column(Integer, nullable=True)
    attempt_count = Column(Integer, nullable=False, default=0)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    delivered_at = Column(DateTime(timezone=True), nullable=True)


class DataRetentionPolicy(Base):
    __tablename__ = "data_retention_policies"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    jurisdiction_code = Column(String(8), nullable=False, default="IN")
    record_category = Column(String(64), nullable=False) # KYC_IDENTITY | TRANSACTION_FRAUD | AUDIT_LOGS
    retention_days = Column(Integer, nullable=False, default=1825) # 5 years (PMLA Sec 12)
    legal_hold_enabled = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class FraudRule(Base):
    __tablename__ = "fraud_rules"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    rule_code = Column(String(64), nullable=False)
    name = Column(String(150), nullable=False)
    rule_type = Column(String(32), nullable=False) # VELOCITY | GEO_ANOMALY | DEVICE_FINGERPRINT
    threshold_config = Column(JSON, nullable=False)
    risk_points = Column(Integer, nullable=False, default=25)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "rule_code", name="uq_tenant_fraud_rule_code"),
        Index("ix_fraud_rules_tenant_type", "tenant_id", "rule_type"),
    )


class ComplianceAlert(Base):
    __tablename__ = "compliance_alerts"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    assessment_id = Column(String(36), ForeignKey("fraud_assessments.id", ondelete="CASCADE"), nullable=False, index=True)
    transaction_id = Column(String(128), nullable=False, index=True)
    severity = Column(String(16), nullable=False, default="HIGH") # HIGH | CRITICAL
    fraud_score = Column(Float, nullable=False)
    triggered_rules = Column(JSON, nullable=True)
    notification_status = Column(String(32), nullable=False, default="QUEUED") # QUEUED | SENT | FAILED
    notification_channels = Column(JSON, nullable=True)
    status = Column(String(32), nullable=False, default="OPEN") # OPEN | UNDER_INVESTIGATION | ACKNOWLEDGED | ESCALATED | RESOLVED | FALSE_POSITIVE
    assigned_to = Column(String(64), nullable=True)
    acknowledged_by = Column(String(64), nullable=True)
    acknowledged_at = Column(DateTime(timezone=True), nullable=True)
    resolution_notes = Column(Text, nullable=True)
    resolved_by = Column(String(64), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        Index("ix_compliance_alerts_tenant_status", "tenant_id", "status"),
    )


class TransactionEvent(Base):
    __tablename__ = "transaction_events"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    transaction_id = Column(String(128), nullable=False)
    customer_ref = Column(String(128), nullable=True, index=True)
    device_fingerprint = Column(String(128), nullable=True, index=True)
    ip_address = Column(String(64), nullable=True)
    amount = Column(Numeric(18, 4), nullable=False)
    currency = Column(String(8), nullable=False, default="INR")
    request_sha256 = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False, default="RECEIVED")
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "transaction_id", name="uq_tx_event_tenant_tx"),
        Index("ix_tx_events_tenant_created", "tenant_id", "created_at"),
    )


class FraudIdempotencyRecord(Base):
    __tablename__ = "fraud_idempotency_records"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    idempotency_key = Column(String(128), nullable=False)
    request_sha256 = Column(String(64), nullable=False)
    response_status = Column(Integer, nullable=False, default=200)
    response_payload = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_fraud_idemp_tenant_key"),
    )


class CustomerBehaviorProfile(Base):
    __tablename__ = "customer_behavior_profiles"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    customer_ref = Column(String(128), nullable=False)
    tx_count_5m = Column(Integer, nullable=False, default=0)
    tx_count_1h = Column(Integer, nullable=False, default=0)
    tx_count_24h = Column(Integer, nullable=False, default=0)
    rolling_amount_24h = Column(Numeric(18, 4), nullable=False, default=0)
    failed_attempts_24h = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "customer_ref", name="uq_cust_profile_tenant_ref"),
    )


class DeviceProfile(Base):
    __tablename__ = "device_profiles"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    device_fingerprint = Column(String(128), nullable=False)
    tx_count_24h = Column(Integer, nullable=False, default=0)
    distinct_customers_24h = Column(Integer, nullable=False, default=0)
    is_blocked = Column(Boolean, nullable=False, default=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "device_fingerprint", name="uq_device_profile_tenant_fp"),
    )


class TransactionFeature(Base):
    __tablename__ = "transaction_features"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    assessment_id = Column(String(36), ForeignKey("fraud_assessments.id", ondelete="CASCADE"), nullable=False, index=True)
    transaction_id = Column(String(128), nullable=False, index=True)
    feature_schema_version = Column(String(16), nullable=False, default="v1")
    features_json = Column(JSON, nullable=False)
    feature_source = Column(String(32), nullable=False, default="REQUEST_AND_PROFILE")
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class FraudDecisionReason(Base):
    __tablename__ = "fraud_decision_reasons"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    assessment_id = Column(String(36), ForeignKey("fraud_assessments.id", ondelete="CASCADE"), nullable=False, index=True)
    reason_type = Column(String(32), nullable=False) # ML_FACTOR | RULE_MATCH | POLICY_OVERRIDE
    reason_code = Column(String(64), nullable=False)
    description = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class FraudRuleVersion(Base):
    __tablename__ = "fraud_rule_versions"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    rule_id = Column(String(36), ForeignKey("fraud_rules.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(Integer, nullable=False, default=1)
    definition_json = Column(JSON, nullable=False)
    created_by = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class FraudPolicyVersion(Base):
    __tablename__ = "fraud_policy_versions"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    policy_version = Column(String(32), nullable=False)
    review_threshold = Column(Float, nullable=False, default=0.30)
    decline_threshold = Column(Float, nullable=False, default=0.70)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "policy_version", name="uq_fraud_policy_tenant_ver"),
    )


class FraudCase(Base):
    __tablename__ = "fraud_cases"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    assessment_id = Column(String(36), ForeignKey("fraud_assessments.id", ondelete="CASCADE"), nullable=False, index=True)
    transaction_id = Column(String(128), nullable=False, index=True)
    status = Column(String(32), nullable=False, default="OPEN") # OPEN | IN_REVIEW | ESCALATED | RESOLVED
    assigned_to = Column(String(64), nullable=True)
    analyst_notes = Column(Text, nullable=True)
    resolution_outcome = Column(String(32), nullable=True) # CONFIRMED_FRAUD | FALSE_POSITIVE | INCONCLUSIVE
    resolved_by = Column(String(64), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        Index("ix_fraud_cases_tenant_status", "tenant_id", "status"),
    )


class FraudFeedback(Base):
    __tablename__ = "fraud_feedback"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    assessment_id = Column(String(36), ForeignKey("fraud_assessments.id", ondelete="CASCADE"), nullable=False, index=True)
    transaction_id = Column(String(128), nullable=False, index=True)
    verified_label = Column(String(32), nullable=False) # CONFIRMED_FRAUD | CONFIRMED_LEGIT
    label_source = Column(String(64), nullable=False, default="ANALYST_REVIEW")
    labeled_by = Column(String(64), nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class FraudModelDeployment(Base):
    __tablename__ = "fraud_model_deployments"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    model_version = Column(String(32), nullable=False, unique=True)
    algorithm = Column(String(64), nullable=False)
    role = Column(String(32), nullable=False, default="CANDIDATE") # CHAMPION | SHADOW | CANDIDATE | RETIRED
    artifact_sha256 = Column(String(64), nullable=False)
    deployed_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class FraudModelEvaluation(Base):
    __tablename__ = "fraud_model_evaluations"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    model_version = Column(String(32), nullable=False, index=True)
    algorithm = Column(String(64), nullable=False)
    precision = Column(Float, nullable=False)
    recall = Column(Float, nullable=False)
    pr_auc = Column(Float, nullable=False)
    brier_score = Column(Float, nullable=True)
    avg_latency_ms = Column(Float, nullable=False)
    metrics_json = Column(JSON, nullable=True)
    evaluated_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class FraudOutboxEvent(Base):
    __tablename__ = "fraud_outbox_events"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    topic = Column(String(128), nullable=False)
    payload = Column(JSON, nullable=False)
    status = Column(String(32), nullable=False, default="pending_dispatch")
    retry_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class FraudAuditLog(Base):
    __tablename__ = "fraud_audit_logs"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(64), nullable=False, index=True)
    event_type = Column(String(64), nullable=False)
    actor_id = Column(String(64), nullable=False)
    event_data = Column(JSON, nullable=False)
    event_hash = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
