# FEONK UBO Verification

**Module:** `services/api/src/kyb/bo_engine.py` (`BeneficialOwnershipEngine`)

## Verified Calculation Behavior
- Supports direct, indirect, and multi-layer ownership traversal via DFS (`evaluate_ownership_graph`).
- Detects circular ownership paths (`circular_ownership_detected`, `circular_paths`) without infinite loops.
- Applies RBI constitution thresholds (`PRIVATE_LIMITED`: `10.0%`) and supports SMO fallback (`has_control_or_smo`).
- **Observed Validation Run (2026-12-02):** `SUB1` owned 60% by `HOLDCO` (which is 50% owned by `IND_A`) and 40% directly by `IND_B` -> `IND_A = 30.0%` (`qualifies_as_bo=True`), `IND_B = 40.0%` (`qualifies_as_bo=True`), `circular_ownership_detected=False`.
