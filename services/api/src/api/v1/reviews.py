import time
from typing import Dict, Optional, Any
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from services.api.src.core.auth import get_current_user, UserClaims, require_permission

router = APIRouter(prefix="/applications/{application_id}/lock", tags=["Reviewer Operations"])

class LockStatusResponse(BaseModel):
    application_id: str
    is_locked: bool
    locked_by: Optional[str] = None
    locked_at: Optional[float] = None
    expires_in_seconds: Optional[float] = None

# Thread-safe in-memory lock registry (backed by Redis in production)
class ReviewerLockManager:
    def __init__(self, lock_ttl_seconds: int = 900): # 15 minutes
        self.ttl = lock_ttl_seconds
        self._locks: Dict[str, Dict[str, Any]] = {}

    def acquire_lock(self, application_id: str, reviewer_id: str) -> bool:
        now = time.time()
        if application_id in self._locks:
            lock = self._locks[application_id]
            # If active and held by someone else, reject
            if lock["reviewer_id"] != reviewer_id and now - lock["timestamp"] < self.ttl:
                return False
        self._locks[application_id] = {
            "reviewer_id": reviewer_id,
            "timestamp": now
        }
        return True

    def release_lock(self, application_id: str, reviewer_id: str) -> bool:
        if application_id in self._locks:
            if self._locks[application_id]["reviewer_id"] == reviewer_id:
                del self._locks[application_id]
                return True
        return False

    def get_lock(self, application_id: str) -> Optional[Dict[str, Any]]:
        now = time.time()
        if application_id in self._locks:
            lock = self._locks[application_id]
            if now - lock["timestamp"] < self.ttl:
                return lock
            else:
                del self._locks[application_id]
        return None

lock_manager = ReviewerLockManager()

@router.post("", response_model=LockStatusResponse)
async def acquire_application_lock(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:decide"))
):
    """
    Acquire reviewer exclusive lock on application to prevent reviewer collisions.
    """
    acquired = lock_manager.acquire_lock(application_id, claims.user_id)
    if not acquired:
        existing = lock_manager.get_lock(application_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Application is currently locked by reviewer '{existing.get('reviewer_id')}'."
        )
    return LockStatusResponse(
        application_id=application_id,
        is_locked=True,
        locked_by=claims.user_id,
        locked_at=time.time(),
        expires_in_seconds=900
    )

@router.delete("", response_model=LockStatusResponse)
async def release_application_lock(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:decide"))
):
    """
    Release reviewer exclusive lock on application.
    """
    lock_manager.release_lock(application_id, claims.user_id)
    return LockStatusResponse(
        application_id=application_id,
        is_locked=False
    )
