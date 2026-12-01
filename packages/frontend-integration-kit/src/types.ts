/**
 * FEONK KYC Frontend Integration Kit — Core TypeScript Type Definitions
 * Auto-generated from OpenAPI 3.1 & Backend Domain Contracts
 */

export type CustomerType = 'INDIVIDUAL' | 'BUSINESS';

export type ApplicationStatus =
  | 'DRAFT'
  | 'SUBMITTED'
  | 'IN_REVIEW'
  | 'PENDING_SECOND_APPROVAL'
  | 'SENIOR_REVIEW'
  | 'REQUIRES_INFO'
  | 'SAMPLED_AUDIT'
  | 'APPROVED'
  | 'REJECTED'
  | 'ESCALATED';

export type DecisionType =
  | 'APPROVE'
  | 'REJECT'
  | 'REQUEST_MORE_INFO'
  | 'ESCALATE'
  | 'SEND_TO_SENIOR';

export interface Application {
  id: string;
  tenant_id: string;
  customer_type: CustomerType;
  status: ApplicationStatus;
  version: number;
  submitter_id?: string | null;
  submitted_at?: string | null;
  risk_score?: number | null;
  risk_tier?: 'LOW' | 'MEDIUM' | 'HIGH' | null;
  is_pep_or_sanctioned: boolean;
  first_approver_id?: string | null;
  is_auto_approval_sample: boolean;
  created_at: string;
  updated_at: string;
}

export interface CreateApplicationPayload {
  customer_type?: CustomerType;
  full_name: string;
  dob: string;
  tax_id: string;
  phone_number?: string | null;
  email?: string | null;
  policy_version?: string;
  is_pep_or_sanctioned?: boolean;
}

export interface DecisionSubmissionPayload {
  decision: DecisionType;
  reason: string;
  reviewer_id: string;
  version: number;
  reviewer_risk_tier?: string;
  override_reason?: string;
}

export interface DecisionResponse {
  status: string;
  application_id: string;
  new_status: ApplicationStatus;
  version: number;
  decision: DecisionType;
  awaiting_second_approval?: boolean;
  is_override_logged?: boolean;
}

export interface QueueHealthResponse {
  total_pending_review: number;
  queue_by_status: Record<string, number>;
  oldest_in_queue_age_seconds: number;
  sla_warning_count: number;
  sla_breached_count: number;
  active_locks_count: number;
  expired_locks_released: number;
}

export interface PresignedUploadPayload {
  filename: string;
  document_type: 'PAN' | 'PASSPORT' | 'AADHAAR' | 'DRIVING_LICENSE' | 'CORP_REG';
}

export interface PresignedUploadResponse {
  document_id: string;
  application_id: string;
  upload_url: string;
  storage_path: string;
  expires_in_seconds: number;
}

export interface ConfirmUploadPayload {
  file_sha256: string;
  file_size_bytes: number;
  mime_type: string;
}

export interface DocumentResponse {
  id: string;
  application_id: string;
  tenant_id: string;
  document_type: string;
  file_sha256: string;
  storage_path: string;
  file_size_bytes: number;
  mime_type: string;
  ocr_status: string;
  created_at: string;
}

export interface PresignedDownloadResponse {
  document_id: string;
  download_url: string;
  expires_in_seconds: number;
}

export interface DecryptedPIIResponse {
  application_id: string;
  full_name: string;
  dob: string;
  tax_id: string;
  phone_number?: string | null;
  email?: string | null;
  audit_logged: boolean;
  purpose: string;
}

export interface VerificationResponse {
  id: string;
  tenant_id: string;
  application_id: string;
  provider_id: string;
  execution_mode: 'live' | 'sandbox' | 'mock';
  provider_transaction_ref: string | null;
  status: string;
  response_payload: Record<string, any> | null;
  created_at: string;
}

export interface RiskSignal {
  rule_id: string;
  rule_name: string;
  category: 'IDENTITY' | 'DOCUMENT' | 'BEHAVIORAL' | 'COMPLIANCE';
  score_impact: number;
  triggered: boolean;
  explanation: string;
}

export interface RiskAssessmentReport {
  application_id: string;
  tenant_id: string;
  total_risk_score: number;
  risk_tier: 'LOW' | 'MEDIUM' | 'HIGH';
  policy_version: string;
  recommendation: 'AUTO_APPROVE_ELIGIBLE' | 'MANUAL_REVIEW' | 'ESCALATE_TO_COMPLIANCE';
  signals: RiskSignal[];
}

export interface HealthCheckResponse {
  status: string;
  service: string;
  version: string;
  profile: 'lite' | 'full';
  execution_mode: 'sync_dev' | 'async_kafka';
  capabilities: {
    kafka_enabled: boolean;
    lite_mode_reliable_outbox: boolean;
    field_encryption_active: boolean;
    audit_hash_chain_active: boolean;
  };
}

export interface DigiLockerAuthorizeResponse {
  auth_url: string;
  state: string;
  code_verifier: string;
  client_id: string;
  redirect_uri: string;
  mode: string;
  note: string;
}

export interface RequestOTPPayload {
  aadhaar_number?: string | null;
  pan_number?: string | null;
  phone_number?: string | null;
  email?: string | null;
  application_id?: string | null;
  tenant_id?: string | null;
}

export interface RequestOTPResponse {
  session_id: string;
  status: string;
  message: string;
  masked_target: string;
  expires_in_seconds: number;
  test_otp_hint: string;
}

export interface VerifyOTPPayload {
  session_id: string;
  otp: string;
  security_pin?: string;
  phone_number?: string | null;
  email?: string | null;
}

export interface DigiLockerVerificationResult {
  status: string;
  verification_source: string;
  is_government_authenticated: boolean;
  cost_incurred: string;
  verified_demographics: {
    full_name: string;
    dob: string;
    gender: string;
    masked_aadhaar: string;
    address?: string;
    issuing_authority?: string;
  };
  uidai_signature_valid: boolean;
  verifiable_deletion: boolean;
  application_updated: boolean;
  phone_matched_aadhaar?: boolean | null;
  saved_contact_info?: Record<string, string> | null;
}

export interface OcrScanResponse {
  document_type: string;
  ocr_model_version: string;
  overall_confidence: number;
  extracted_fields: Record<string, { value: string; confidence: number }>;
  suggested_form_fields: {
    full_name?: string | null;
    dob?: string | null;
    tax_id?: string | null;
  };
  forensics: {
    tampering_detected: boolean;
    digital_editing_signatures: string[];
    is_standard_id1_aspect_ratio: boolean;
    aspect_ratio: number;
    tamper_flags: string[];
  };
}

export type FraudRiskLevel = 'LOW' | 'MEDIUM' | 'HIGH';

export interface FraudScoreRequest {
  transaction_id: string;
  amount: number;
  transaction_hour: number;
  transaction_frequency: number;
  is_new_device: boolean;
  is_new_location: boolean;
  avg_transaction_amount?: number | null;
  account_age_days?: number | null;
  failed_attempts?: number | null;
  transaction_type?: string | null;
}

export interface FraudScoreResponse {
  transaction_id: string;
  fraud_score: number;
  risk_level: FraudRiskLevel;
  model_version: string;
  assessment_id?: string | null;
  risk_factors: string[];
}

export interface FraudAssessmentHistoryItem {
  id: string;
  transaction_id: string;
  fraud_score: number;
  risk_level: string;
  model_version: string;
  status: string;
  risk_factors?: string[] | null;
  latency_ms?: number | null;
}

export interface UpdateApplicationPayload {
  version: number;
  full_name?: string;
  dob?: string;
  tax_id?: string;
  phone_number?: string;
  email?: string;
  legal_name?: string;
  trade_name?: string;
  nature_of_business?: string;
}

export type NormalizedOutcome = 'APPROVED' | 'REJECTED' | 'NEEDS_CORRECTION' | 'PENDING_REVIEW';

export interface OutcomeFieldIssue {
  field: string;
  reason: string;
}

export interface SupportPathInfo {
  available: boolean;
  type?: string | null;
  message: string;
}

export interface ApplicationOutcomeResponse {
  application_id: string;
  outcome: NormalizedOutcome;
  status: string;
  version: number;
  missing_or_invalid_fields: OutcomeFieldIssue[];
  reason?: string | null;
  can_resubmit: boolean;
  support_path: SupportPathInfo;
}
