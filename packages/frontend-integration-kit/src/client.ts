import { Application, CreateApplicationPayload, DecisionSubmissionPayload, DecisionResponse, HealthCheckResponse } from './types';

export interface FeonkClientOptions {
  baseUrl: string;
  tenantId: string;
}

export class FeonkKycClient {
  private baseUrl: string;
  private tenantId: string;

  constructor(options: FeonkClientOptions) {
    this.baseUrl = options.baseUrl.replace(/\/$/, '');
    this.tenantId = options.tenantId;
  }

  private async request<T>(path: string, options: RequestInit = {}): Promise<T> {
    const headers = new Headers(options.headers || {});
    headers.set('X-Tenant-ID', this.tenantId);
    if (!headers.has('Content-Type')) {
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
}
