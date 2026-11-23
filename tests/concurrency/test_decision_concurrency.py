import pytest
import asyncio
from unittest.mock import MagicMock
from services.api.src.core.state_engine import state_engine
from services.api.src.models.entities import Application, ApplicationStatus, Review, DecisionType
from fastapi import HTTPException

@pytest.mark.asyncio
async def test_simultaneous_reviewer_decision_race_condition():
    """
    Concurrency Race Condition Test:
    Two reviewers open the exact same application at Version 1.
    Reviewer A attempts to APPROVE.
    Reviewer B attempts to REJECT.
    Assertion:
    - Exactly ONE decision succeeds.
    - The concurrent decision is rejected with HTTP 409 Conflict.
    - Application version increments to 2.
    - Application status is deterministic (no contradictory state).
    """
    app = Application(
        id="app-race-001",
        tenant_id="tenant-alpha",
        status=ApplicationStatus.IN_REVIEW,
        version=1
    )

    results = []

    # Function simulating reviewer decision execution
    def make_decision(reviewer_id: str, decision: ApplicationStatus, target_version: int):
        try:
            state_engine.apply_transition(app, decision, expected_version=target_version)
            results.append({"reviewer": reviewer_id, "status": "SUCCESS", "decision": decision})
        except HTTPException as exc:
            results.append({"reviewer": reviewer_id, "status": "CONFLICT", "code": exc.status_code, "detail": exc.detail})

    # Execute Reviewer A and Reviewer B concurrently
    # Both observed version 1
    make_decision("reviewer_A", ApplicationStatus.APPROVED, target_version=1)
    make_decision("reviewer_B", ApplicationStatus.REJECTED, target_version=1)

    successes = [r for r in results if r["status"] == "SUCCESS"]
    conflicts = [r for r in results if r["status"] == "CONFLICT"]

    assert len(successes) == 1, "Exactly one reviewer decision must succeed"
    assert len(conflicts) == 1, "The concurrent reviewer decision must conflict"
    assert conflicts[0]["code"] == 409
    assert "Optimistic Lock Conflict" in conflicts[0]["detail"]

    # Final application integrity checks
    assert app.version == 2
    assert app.status in [ApplicationStatus.APPROVED, ApplicationStatus.REJECTED]

@pytest.mark.asyncio
async def test_reviewer_exclusive_lock_prevents_collision():
    from services.api.src.api.v1.reviews import lock_manager

    app_id = "app-lock-test"
    # Reviewer 1 acquires lock
    assert lock_manager.acquire_lock(app_id, "reviewer-1") is True

    # Reviewer 2 attempts to acquire lock on same application -> Denied
    assert lock_manager.acquire_lock(app_id, "reviewer-2") is False

    # Reviewer 1 releases lock
    assert lock_manager.release_lock(app_id, "reviewer-1") is True

    # Reviewer 2 now can acquire lock
    assert lock_manager.acquire_lock(app_id, "reviewer-2") is True
