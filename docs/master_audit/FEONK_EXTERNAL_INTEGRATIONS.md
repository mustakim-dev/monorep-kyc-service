# FEONK External Integrations

**Modules:** `services/api/src/core/providers.py`, `services/api/src/api/v1/digilocker.py`, `services/api/src/api/v1/individual_kyc.py`

| Provider / Gateway | Code Adapter | Sandbox Verified | Live Status |
|---|---|---|---|
| **Cashfree PAN Sync** | `CashfreePanProvider` | Yes (`tests/unit/test_providers_and_circuit_breaker.py`) | `BLOCKED_EXTERNAL_DEPENDENCY` (needs `CASHFREE_APP_ID`/`SECRET_KEY`) |
| **Income Tax CPC 2.0 SOAP** | `IncomeTaxDeptSoapPanProvider` | Yes (`tests/unit/test_p1_hardening.py`) | `BLOCKED_EXTERNAL_DEPENDENCY` (needs ITD credentials + Class 3 DSC) |
| **DigiLocker OAuth 2.0 + XML** | `digilocker.py` (`/authorize`, `/callback`) | Yes (`tests/unit/test_digilocker_direct_govt.py`) | `BLOCKED_EXTERNAL_DEPENDENCY` (needs MeitY `DIGILOCKER_CLIENT_ID`/`SECRET`) |
| **Bank Penny-Drop** | `BankAccountVerificationProvider` | Yes (`tests/unit/test_retailer_bank_gstin_cpv.py`) | `BLOCKED_EXTERNAL_DEPENDENCY` (needs live Cashfree keys) |
| **GSTIN Registry** | `GstinVerificationProvider` | Yes (`tests/unit/test_retailer_bank_gstin_cpv.py`) | `BLOCKED_EXTERNAL_DEPENDENCY` (needs live API keys) |
| **Face Match & Liveness** | `FaceMatchLivenessProvider` | Yes (`tests/unit/test_retailer_bank_gstin_cpv.py`) | `BLOCKED_EXTERNAL_DEPENDENCY` (needs `FACE_MATCH_API_URL`/`KEY`) |
| **AML / Sanctions** | `aml_and_periodic.py` | Yes (`tests/api/test_aml_and_periodic_phase_c.py`) | `BLOCKED_EXTERNAL_DEPENDENCY` (needs `AML_PROVIDER_API_KEY`) |
