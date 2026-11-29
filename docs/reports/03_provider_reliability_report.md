# Production Readiness Artifact 3: Provider Reliability Report

## 1. Executive Summary
- **Provider Architecture:** Pluggable providers with Sandbox, Mock, and Live modes.
- **Circuit Breaker Strategy:** Trips to `OPEN` on 3 consecutive failures; self-heals via `HALF_OPEN`.
- **Deduplication:** Standardized SHA-256 identity hash prevents duplicate upstream provider costs.
- **Result:** **PASSED**

## 2. Verification Mode Breakdown
- `PAN_NSDL_SANDBOX`: Sandbox mode active with deterministic mock registry fallbacks and full transparency.
- `DIGILOCKER_SANDBOX`: OTP mock verification active.
- `PAN_NSDL_LIVE` / `SUREPASS_NSDL_LIVE` / `CASHFREE_NSDL_LIVE`: Real HTTPS government aggregator integration via `PAN_PROVIDER_MODE=live` & `PAN_PROVIDER_API_KEY`.
- Provenance reference: Every verification records unique upstream provider transaction ID in the cryptographic audit trail.
- Document Prerequisite: Strict rejection (`HTTP 400 Bad Request`) if verification is triggered without an uploaded, verified document.
- 3-Way Reconciliation: Reconciles Form Input vs Document OCR vs Government Database records with full discrepancy reporting.
