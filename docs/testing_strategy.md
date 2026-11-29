# FEONK KYC — Comprehensive Testing Strategy & Runbook

## 1. Testing Pyramid Architecture

The FEONK KYC platform enforces a 5-tier test pyramid guaranteeing security, concurrency safety, audit integrity, and regulatory compliance.

```
                    ▲
                  /   \
                 / E2E \       Tier 5: Full KYC Lifecycle (End-to-End)
                /-------\
               / Concur- \     Tier 4: Race Condition & Concurrency Suite
              /   rency   \
             /-------------\
            /  Penetration  \  Tier 3: Automated Cross-Tenant Attacks
           /-----------------\
          /  OCR & Provider   \ Tier 2: Field Precision & Circuit Breakers
         /---------------------\
        /  Unit & Cryptography  \ Tier 1: AES-GCM-256, Hash Chains, State Rules
       /-------------------------\
```

---

## 2. Test Suites Directory Structure

```
tests/
├── unit/
│   ├── test_security_encryption.py       # AES-GCM-256 field encryption & tamper detection
│   ├── test_audit_chain.py               # HMAC-SHA256 hash chain & checkpoint validation
│   ├── test_audit_tamper_detection.py    # Detection of altered, deleted, or reordered audit events
│   ├── test_auth_rbac.py                 # JWT generation, token expiry, RBAC permissions
│   ├── test_cross_tenant_attack.py       # Header spoofing, token forgery, unauthorized access
│   ├── test_document_pipeline.py         # S3 SigV4 presigned URLs & EICAR antivirus scanner
│   ├── test_forensics_and_verification.py# Image forensics (Photoshop/Canva/GIMP), aspect ratio, PAN surname check & prereqs
│   ├── test_ocr_evaluation.py            # Ground-truth regex parsing & Small->Medium escalation
│   ├── test_operational_governance.py    # Separation of duties (403), Four-Eyes dual control, QA sampling, 15m locks
│   ├── test_validation_rules.py          # Cross-field matching (Name, DOB, PAN) & expiration checks
│   ├── test_providers_and_circuit_breaker.py # Circuit breaker trip, retry & deduplication cache
│   ├── test_risk_engine.py               # Explainable risk scoring & sanctions signals
│   ├── test_outbox_relay.py              # Transactional outbox batching & retry backoff
│   ├── test_logging_sanitizer.py         # Zero-PII log sanitization & redaction
│   └── test_health_and_tenant.py         # Health checks & tenant isolation middleware
├── concurrency/
│   └── test_decision_concurrency.py      # Simultaneous reviewer decision race condition tests
└── integration/
    └── test_full_lifecycle.py            # Complete 10-step end-to-end KYC onboarding lifecycle
```

---

## 3. Running Test Suites

### Complete Test Execution
```bash
# Run all 66 tests across all categories
python3 -m pytest tests -v

# Run with coverage report
python3 -m pytest tests --cov=services/api -v
```

### Targeted Test Execution
```bash
# 1. High-Concurrency Race Condition Suite
pytest tests/concurrency -v

# 2. Automated Penetration & Cross-Tenant Attack Suite
pytest tests/unit/test_cross_tenant_attack.py -v

# 3. Cryptographic Audit Chain Tamper Tests
pytest tests/unit/test_audit_tamper_detection.py -v

# 4. OCR Multi-Tier Escalation & Accuracy Benchmark
pytest tests/unit/test_ocr_evaluation.py -v

# 5. Full End-to-End Lifecycle Integration Test
pytest tests/integration/test_full_lifecycle.py -v
```

---

## 4. Continuous Integration & Quality Gates

The CI pipeline (`.github/workflows/ci.yml`) enforces the following gates before merge approval:
1. **Zero Test Failures:** All 50 tests must pass 100%.
2. **OpenAPI Schema Synchronization:** Fails if `packages/frontend-integration-kit/openapi.json` diverges from the live backend routes.
3. **10 Production Reports Verification:** Fails if any of the mandatory production readiness artifacts in `docs/reports/` are missing.
