import {
  Application,
  CreateApplicationPayload,
  UpdateApplicationPayload,
  ApplicationOutcomeResponse,
  DecisionSubmissionPayload,
  DecisionResponse,
  PresignedUploadPayload,
  PresignedUploadResponse,
  ConfirmUploadPayload,
  DocumentResponse,
  PresignedDownloadResponse,
  DecryptedPIIResponse,
  VerificationResponse,
  RiskAssessmentReport,
  QueueHealthResponse,
  HealthCheckResponse,
  FraudScoreRequest,
  FraudScoreResponse,
  FraudAssessmentHistoryItem
} from './types';

export interface FeonkClientOptions {
  baseUrl: string;
  tenantId: string;
  apiKey?: string;
  bearerToken?: string;
}

export class FeonkKycClient {
  private baseUrl: string;
  private tenantId: string;
  private apiKey?: string;
  private bearerToken?: string;

  constructor(options: FeonkClientOptions) {
    this.baseUrl = options.baseUrl.replace(/\/$/, '');
    this.tenantId = options.tenantId;
    this.apiKey = options.apiKey;
    this.bearerToken = options.bearerToken;
  }

  private async request<T>(path: string, options: RequestInit = {}): Promise<T> {
    const headers = new Headers(options.headers || {});
    headers.set('X-Tenant-ID', this.tenantId);
    if (this.bearerToken) {
      headers.set('Authorization', `Bearer ${this.bearerToken}`);
    } else if (this.apiKey) {
      headers.set('X-API-Key', this.apiKey);
    }

    if (!headers.has('Content-Type') && options.body) {
      headers.set('Content-Type', 'application/json');
    }

    const response = await fetch(`${this.baseUrl}${path}`, {
      ...options,
      headers
    });

    if (!response.ok) {
      const errorBody = await response.json().catch(() => ({ detail: response.statusText }));
      throw new Error(`FEONK KYC Error [${response.status}]: ${JSON.stringify(errorBody)}`);
    }

    return response.json() as Promise<T>;
  }

  async getHealth(): Promise<HealthCheckResponse> {
    return this.request<HealthCheckResponse>('/health');
  }

  async createApplication(payload: CreateApplicationPayload, idempotencyKey?: string): Promise<Application> {
    const headers: Record<string, string> = {};
    if (idempotencyKey) {
      headers['Idempotency-Key'] = idempotencyKey;
    }
    return this.request<Application>('/api/v1/applications', {
      method: 'POST',
      body: JSON.stringify(payload),
      headers
    });
  }

  async getApplication(applicationId: string): Promise<Application> {
    return this.request<Application>(`/api/v1/applications/${applicationId}`);
  }

  async correctApplication(applicationId: string, payload: UpdateApplicationPayload): Promise<Application> {
    return this.request<Application>(`/api/v1/applications/${applicationId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload)
    });
  }

  async getApplicationOutcome(applicationId: string): Promise<ApplicationOutcomeResponse> {
    return this.request<ApplicationOutcomeResponse>(`/api/v1/applications/${applicationId}/outcome`);
  }

  async submitApplication(applicationId: string, version: number, enableQaSampling: boolean = false): Promise<Application> {
    return this.request<Application>(`/api/v1/applications/${applicationId}/submit`, {
      method: 'POST',
      body: JSON.stringify({ version, enable_qa_sampling: enableQaSampling })
    });
  }

  async submitDecision(applicationId: string, payload: DecisionSubmissionPayload, idempotencyKey?: string): Promise<DecisionResponse> {
    const headers: Record<string, string> = {};
    if (idempotencyKey) {
      headers['Idempotency-Key'] = idempotencyKey;
    }
    return this.request<DecisionResponse>(`/api/v1/applications/${applicationId}/decisions`, {
      method: 'POST',
      body: JSON.stringify(payload),
      headers
    });
  }

  async requestPresignedUpload(applicationId: string, payload: PresignedUploadPayload): Promise<PresignedUploadResponse> {
    return this.request<PresignedUploadResponse>(`/api/v1/applications/${applicationId}/documents/presigned-upload`, {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  }

  async confirmDocumentUpload(applicationId: string, documentId: string, payload: ConfirmUploadPayload): Promise<DocumentResponse> {
    return this.request<DocumentResponse>(`/api/v1/applications/${applicationId}/documents/${documentId}/confirm`, {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  }

  async requestPresignedDownload(applicationId: string, documentId: string): Promise<PresignedDownloadResponse> {
    return this.request<PresignedDownloadResponse>(`/api/v1/applications/${applicationId}/documents/${documentId}/download`);
  }

  async getDecryptedPii(applicationId: string, purpose: string): Promise<DecryptedPIIResponse> {
    const query = new URLSearchParams({ purpose }).toString();
    return this.request<DecryptedPIIResponse>(`/api/v1/applications/${applicationId}/pii?${query}`);
  }

  async triggerVerification(applicationId: string, documentType: string = 'PAN'): Promise<VerificationResponse> {
    return this.request<VerificationResponse>(`/api/v1/applications/${applicationId}/verifications`, {
      method: 'POST',
      body: JSON.stringify({ document_type: documentType })
    });
  }

  async assessRisk(applicationId: string): Promise<RiskAssessmentReport> {
    return this.request<RiskAssessmentReport>(`/api/v1/applications/${applicationId}/risk-assessment`, {
      method: 'POST'
    });
  }

  async getApplicationTracking(applicationId: string): Promise<any> {
    return this.request<any>(`/api/v1/applications/${applicationId}/tracking`);
  }

  async finalizeApplication(applicationId: string): Promise<any> {
    return this.request<any>(`/api/v1/applications/${applicationId}/finalize`, {
      method: 'POST'
    });
  }

  async getApplicationAuditTrail(applicationId: string): Promise<any> {
    return this.request<any>(`/api/v1/applications/${applicationId}/audit-trail`);
  }

  async getQueueHealth(): Promise<QueueHealthResponse> {
    return this.request<QueueHealthResponse>('/api/v1/applications/queue/health');
  }

  async getDigiLockerAuthorizeUrl(applicationId?: string): Promise<{ auth_url: string; state: string; code_verifier: string }> {
    const query = applicationId ? `?application_id=${encodeURIComponent(applicationId)}` : '';
    return this.request<{ auth_url: string; state: string; code_verifier: string }>(`/api/v1/digilocker/authorize${query}`);
  }

  async requestDigiLockerOTP(payload: { aadhaar_number?: string; pan_number?: string; phone_number?: string; email?: string; application_id?: string }): Promise<{ session_id: string; status: string; message: string; masked_target: string }> {
    return this.request<{ session_id: string; status: string; message: string; masked_target: string }>('/api/v1/digilocker/request-otp', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  }

  async verifyDigiLockerOTP(payload: { session_id: string; otp: string; security_pin?: string; phone_number?: string; email?: string }): Promise<any> {
    return this.request<any>('/api/v1/digilocker/verify-otp', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  }

  async scoreTransactionFraud(payload: FraudScoreRequest): Promise<FraudScoreResponse> {
    return this.request<FraudScoreResponse>('/fraud/score', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  }

  async getTransactionFraudAssessments(transactionId: string): Promise<FraudAssessmentHistoryItem[]> {
    return this.request<FraudAssessmentHistoryItem[]>(`/fraud/assessments/${encodeURIComponent(transactionId)}`);
  }
}
