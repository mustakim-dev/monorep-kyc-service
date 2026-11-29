# FEONK KYC — Logging & Observability Specification

## 1. Overview & Observability Directives

In financial-grade KYC/KYB infrastructure, application logs and distributed traces must adhere to two conflicting requirements:
1. **High Diagnostic Observability:** Granular visibility into workflow transitions, latency, errors, and external provider interactions.
2. **Strict Zero-PII Leakage:** Complete prohibition against writing raw Personally Identifiable Information (PAN, Aadhaar, SSN, DOB, Passwords, or JWT tokens) to stdout, monitoring backends (Datadog, Grafana Loki, ELK), or metrics systems.

---

## 2. Structured JSON Logging Architecture

All application services format logs as single-line canonical JSON via `services.api.src.core.logging_sanitizer.JsonFormatter`:

```json
{
  "timestamp": "2026-11-24T00:10:00.123Z",
  "level": "INFO",
  "logger": "RequestLogger",
  "message": "Completed Request: POST /api/v1/applications -> 201 (18.42ms)",
  "module": "logging",
  "line": 32,
  "correlation_id": "c8f5f690-e593-4a18-97ef-32b0a1d48c90",
  "tenant_id": "tenant-fintech-prod"
}
```

### Contextual Fields
- `correlation_id`: Propagated from `X-Correlation-ID` header or generated at ingress. Traces requests across API, Outbox Relay, and Workers.
- `tenant_id`: Mandatory tenant context to enable multi-tenant log filtering without cross-tenant noise.

---

## 3. Real-Time PII Scrubbing Rules

The `PIISanitizerFilter` intercepts every log record before output and redacts sensitive patterns:

| Pattern Category | Regular Expression Target | Redacted Output |
|---|---|---|
| **Indian PAN Card** | `\b[A-Z]{5}[0-9]{4}[A-Z]\b` | `[REDACTED_PAN]` |
| **Aadhaar Card** | `\b\d{4}\s?\d{4}\s?\d{4}\b` | `[REDACTED_AADHAAR]` |
| **Email Address** | Standard RFC 5322 regex | `[REDACTED_EMAIL]` |
| **Mobile Phone** | `(?:\+91|91)?[6-9]\d{9}` | `[REDACTED_PHONE]` |
| **Bearer Tokens & Passwords** | `(?i)(bearer\s+[^\s]+|secret_key\s*[:=]\s*[^\s]+)` | `[REDACTED_SECRET]` |

---

## 4. Audit Logs vs Application Logs

It is critical to distinguish between **Application Logs** and **Cryptographic Audit Logs**:

- **Application Logs (`stdout`):** Transient diagnostic output, scrubbed of all PII, ingested by Grafana Loki and retained for 14–30 days.
- **Audit Logs (`audit_logs` table):** Legally binding, immutable, tamper-evident hash chain records ($H_n = \text{HMAC-SHA256}(H_{n-1} \parallel \text{timestamp} \parallel \text{data} \parallel \text{tenant})$) with periodic signed checkpoints, retained for 7+ years for regulatory compliance.

---

## 5. Kafka, Prometheus & Grafana Monitoring Stack

The platform includes a pre-configured, zero-config **Prometheus + Grafana + Loki + Kafka UI** stack located in `deploy/monitoring/`:

### Service Endpoints

| Service | Port | Description |
| :--- | :---: | :--- |
| **Grafana Dashboard** | `http://localhost:3000` | Unified production operations dashboard (Zero-auth dev login: `admin` / `admin`). |
| **Prometheus Server** | `http://localhost:9090` | Time-series scraper scraping `http://feonk-api:8000/metrics`. |
| **Grafana Loki** | `http://localhost:3100` | Centralized log ingestion and indexer for structured JSON logs. |
| **Kafka Management UI** | `http://localhost:8085` | Visual dashboard for Kafka topics (`kyc.document.ocr.requested`), consumer lag, and partitions. |

### How to Start the Observability Stack

```bash
# 1. Start Observability & Logs Stack (Prometheus + Grafana + Loki + Kafka UI)
make up-monitoring

# 2. Or Start Full Production Stack (+ Kafka + OCR Workers + Monitoring)
make up-full
```

### Pre-Configured Grafana Dashboard
The dashboard (`deploy/monitoring/grafana/provisioning/dashboards/feonk_kyc_dashboard.json`) automatically loads with:
- **KYC Overview & SLA Health:** Total applications, pending queue count, SLA breaches (>24h), and active lock leases.
- **Compliance Review Breakdown:** Pie chart of the 5 review actions (`APPROVE`, `REJECT`, `REQUEST_MORE_INFO`, `ESCALATE`, `SEND_TO_SENIOR`).
- **External Provider Health:** NSDL and DigiLocker verification success/failure rates and circuit breaker trips.
- **API Performance:** HTTP request rates (req/sec) and response latency distribution.
- **Centralized Live Logs (Loki):** Real-time log stream showing zero-PII scrubbed events with correlation IDs.
