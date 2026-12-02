# FEONK AML & Compliance

**Modules:** `services/api/src/api/v1/aml_and_periodic.py`, `services/api/src/core/risk_engine.py`, `services/api/src/kyb/jurisdiction_policies.py`

## Capabilities
- PEP & Sanctions screening (`POST/GET /api/v1/kyc/{id}/screening`) with fuzzy/alias matching, false-positive match resolution (`matches/{mid}/resolve`), STR export (`screening/export-str`), and periodic KYC review scheduling (`periodic-review`, `send-notice`).
- Jurisdiction policy engine (`IN`, `US`, `GB`, `EU`, `SG`, `AE`).
- Separation of KYC identity risk (`risk_engine.py`) from transaction fraud risk (`fraud/`).
- Verified by `tests/api/test_aml_and_periodic_phase_c.py` and `tests/unit/test_p3_p4_aws_and_jurisdictions.py`.
