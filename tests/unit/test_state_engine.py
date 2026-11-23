import pytest
from services.api.src.models.entities import Application, ApplicationStatus
from services.api.src.core.state_engine import state_engine, WorkflowStateError
from fastapi import HTTPException

def test_valid_workflow_state_transitions():
    app = Application(
        id="app-1",
        tenant_id="tenant-1",
        status=ApplicationStatus.DRAFT,
        version=1
    )

    # DRAFT -> SUBMITTED
    state_engine.apply_transition(app, ApplicationStatus.SUBMITTED, expected_version=1)
    assert app.status == ApplicationStatus.SUBMITTED
    assert app.version == 2

    # SUBMITTED -> IN_REVIEW
    state_engine.apply_transition(app, ApplicationStatus.IN_REVIEW, expected_version=2)
    assert app.status == ApplicationStatus.IN_REVIEW
    assert app.version == 3

    # IN_REVIEW -> APPROVED
    state_engine.apply_transition(app, ApplicationStatus.APPROVED, expected_version=3)
    assert app.status == ApplicationStatus.APPROVED
    assert app.version == 4

def test_illegal_workflow_transitions_rejected():
    app = Application(
        id="app-2",
        tenant_id="tenant-1",
        status=ApplicationStatus.DRAFT,
        version=1
    )

    # Illegal: DRAFT directly to APPROVED
    with pytest.raises(HTTPException) as exc:
        state_engine.apply_transition(app, ApplicationStatus.APPROVED, expected_version=1)
    assert exc.value.status_code == 422
    assert "Invalid workflow transition" in exc.value.detail

def test_terminal_state_immutability():
    app = Application(
        id="app-3",
        tenant_id="tenant-1",
        status=ApplicationStatus.APPROVED,
        version=5
    )

    # Illegal: Changing finalized APPROVED to REJECTED
    with pytest.raises(HTTPException) as exc:
        state_engine.apply_transition(app, ApplicationStatus.REJECTED, expected_version=5)
    assert exc.value.status_code == 422
    assert "Cannot transition finalized application" in exc.value.detail

def test_optimistic_locking_version_mismatch():
    app = Application(
        id="app-4",
        tenant_id="tenant-1",
        status=ApplicationStatus.SUBMITTED,
        version=2
    )

    # Stale version provided by concurrent reviewer
    with pytest.raises(HTTPException) as exc:
        state_engine.apply_transition(app, ApplicationStatus.IN_REVIEW, expected_version=1)
    assert exc.value.status_code == 409
    assert "Optimistic Lock Conflict" in exc.value.detail
