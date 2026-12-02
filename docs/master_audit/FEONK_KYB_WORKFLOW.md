# FEONK KYB Workflow

**Modules:** `services/api/src/api/v1/business_kyb.py`, `services/api/src/kyb/validators.py`, `services/api/src/kyb/enums.py`

## Capabilities
- Legal entity onboarding (`CIN`, `LLPIN`, `GSTIN`, constitution type, registered/operating addresses, business activity).
- Authorised signatory registration and purpose-bound business document validation (`validate-document-purpose`).
- Beneficial owner capture and ownership link registration feeding `BeneficialOwnershipEngine`.
- Verified via `tests/api/test_business_kyb_api.py` and `tests/unit/test_kyb_and_validators.py`.
