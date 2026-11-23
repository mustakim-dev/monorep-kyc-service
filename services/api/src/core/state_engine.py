from typing import Set, Dict, Tuple
from fastapi import HTTPException, status
from services.api.src.models.entities import ApplicationStatus, Application

class WorkflowStateError(Exception):
    def __init__(self, message: str, current_status: ApplicationStatus, target_status: ApplicationStatus):
        super().__init__(message)
        self.current_status = current_status
        self.target_status = target_status

class WorkflowStateEngine:
    """
    Formal state machine for KYC / KYB Applications.
    Enforces deterministic state transitions and atomic concurrency checks.
    
    Valid Transitions:
    - DRAFT -> SUBMITTED
    - SUBMITTED -> IN_REVIEW
    - IN_REVIEW -> APPROVED | REJECTED | ESCALATED
    - ESCALATED -> IN_REVIEW | APPROVED | REJECTED
    
    Terminal states: APPROVED, REJECTED
    """
    ALLOWED_TRANSITIONS: Dict[ApplicationStatus, Set[ApplicationStatus]] = {
        ApplicationStatus.DRAFT: {
            ApplicationStatus.SUBMITTED
        },
        ApplicationStatus.SUBMITTED: {
            ApplicationStatus.IN_REVIEW,
            ApplicationStatus.REJECTED # Can be rejected if initial checks fail
        },
        ApplicationStatus.IN_REVIEW: {
            ApplicationStatus.APPROVED,
            ApplicationStatus.REJECTED,
            ApplicationStatus.ESCALATED
        },
        ApplicationStatus.ESCALATED: {
            ApplicationStatus.IN_REVIEW,
            ApplicationStatus.APPROVED,
            ApplicationStatus.REJECTED
        },
        ApplicationStatus.APPROVED: set(), # Terminal
        ApplicationStatus.REJECTED: set(), # Terminal
    }

    @classmethod
    def validate_transition(cls, current_status: ApplicationStatus, target_status: ApplicationStatus) -> bool:
        if current_status in [ApplicationStatus.APPROVED, ApplicationStatus.REJECTED]:
            raise WorkflowStateError(
                f"Cannot transition finalized application in status '{current_status.value}' to '{target_status.value}'. Final decisions are immutable.",
                current_status,
                target_status
            )
        
        allowed = cls.ALLOWED_TRANSITIONS.get(current_status, set())
        if target_status not in allowed:
            raise WorkflowStateError(
                f"Invalid workflow transition: '{current_status.value}' -> '{target_status.value}'. Allowed transitions: {[s.value for s in allowed]}",
                current_status,
                target_status
            )
        return True

    @classmethod
    def apply_transition(cls, application: Application, target_status: ApplicationStatus, expected_version: int) -> Application:
        """
        Executes transition with optimistic concurrency lock verification.
        """
        if application.version != expected_version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Optimistic Lock Conflict: Application version is {application.version}, but request specified version {expected_version}."
            )
        
        try:
            cls.validate_transition(application.status, target_status)
        except WorkflowStateError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc)
            )
        
        application.status = target_status
        application.version += 1
        return application

state_engine = WorkflowStateEngine()
