/**
 * FEONK KYC Frontend Integration Kit — Core TypeScript Type Definitions
 * Auto-generated from OpenAPI 3.1 & Backend Domain Contracts
 */

export type CustomerType = 'INDIVIDUAL' | 'BUSINESS';

export type ApplicationStatus =
  | 'DRAFT'
  | 'SUBMITTED'
  | 'IN_REVIEW'
  | 'APPROVED'
  | 'REJECTED'
  | 'ESCALATED';

export type DecisionType = 'APPROVED' | 'REJECTED' | 'ESCALATED';

export interface Application {
  id: string;
  tenant_id: string;
  customer_type: CustomerType;
  status: ApplicationStatus;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface CreateApplicationPayload {
  customer_type?: CustomerType;
  full_name: string;
  dob: string;
  tax_id: string;
  policy_version?: string;
}

export interface DecisionSubmissionPayload {
  decision: DecisionType;
  reason: string;
  reviewer_id: string;
  version: number;
}

export interface DecisionResponse {
  status: string;
  application_id: string;
  new_status: ApplicationStatus;
  version: number;
  decision: DecisionType;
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
