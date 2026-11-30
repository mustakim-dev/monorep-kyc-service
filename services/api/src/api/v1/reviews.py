import time
import json
from typing import Dict, Optional, Any, List
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
import redis.asyncio as aioredis

from services.api.src.config import settings
from services.api.src.core.database import get_db_session
from services.api.src.models.entities import Application, ApplicationStatus
from services.api.src.core.auth import get_current_user, UserClaims, require_permission

router = APIRouter(prefix="/applications", tags=["Reviewer Operations & SLA Queue Health"])

class LockStatusResponse(BaseModel):
    application_id: str
    is_locked: bool
    locked_by: Optional[str] = None
    locked_at: Optional[float] = None
    expires_in_seconds: Optional[float] = None

class QueueHealthResponse(BaseModel):
    total_pending_review: int
    queue_by_status: Dict[str, int]
    oldest_in_queue_age_seconds: float
    sla_warning_count: int # Waiting > 12 hours
    sla_breached_count: int # Waiting > 24 hours
    active_locks_count: int
    expired_locks_released: int

# Thread-safe / Redis-backed lock manager with SLA lease sweeping
class ReviewerLockManager:
    def __init__(self, lock_ttl_seconds: int = 900): # 15 minutes lease
        self.ttl = lock_ttl_seconds
        self._locks: Dict[str, Dict[str, Any]] = {}
        self._redis_client: Optional[aioredis.Redis] = None
        self._redis_checked = False

    async def _get_redis(self) -> Optional[aioredis.Redis]:
        if self._redis_client is not None:
            return self._redis_client
        if self._redis_checked and settings.FEONK_ENV != "production":
            return None
        self._redis_checked = True
        try:
            client = aioredis.from_url(
                settings.REDIS_URL,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=0.3,
                socket_timeout=0.3,
            )
            await client.ping()
            self._redis_client = client
            return client
        except Exception:
            return None

    async def async_acquire_lock(self, application_id: str, reviewer_id: str) -> bool:
        redis_conn = await self._get_redis()
        if redis_conn is not None:
            key = f"feonk:lock:app:{application_id}"
            payload = json.dumps({"reviewer_id": reviewer_id, "timestamp": time.time()})
            try:
                # Atomic acquire if not exists
                if await redis_conn.set(key, payload, ex=self.ttl, nx=True):
                    return True
                raw = await redis_conn.get(key)
                if raw and json.loads(raw).get("reviewer_id") == reviewer_id:
                    await redis_conn.set(key, payload, ex=self.ttl)
                    return True
                return False
            except Exception:
                pass
        return self.acquire_lock(application_id, reviewer_id)

    async def async_release_lock(self, application_id: str, reviewer_id: str) -> bool:
        redis_conn = await self._get_redis()
        if redis_conn is not None:
            key = f"feonk:lock:app:{application_id}"
            try:
                raw = await redis_conn.get(key)
                if raw and json.loads(raw).get("reviewer_id") == reviewer_id:
                    await redis_conn.delete(key)
                    return True
                return False
            except Exception:
                pass
        return self.release_lock(application_id, reviewer_id)

    async def async_get_lock(self, application_id: str) -> Optional[Dict[str, Any]]:
        redis_conn = await self._get_redis()
        if redis_conn is not None:
            try:
                raw = await redis_conn.get(f"feonk:lock:app:{application_id}")
                if raw:
                    return json.loads(raw)
                return None
            except Exception:
                pass
        return self.get_lock(application_id)

    async def async_count_active(self) -> int:
        redis_conn = await self._get_redis()
        if redis_conn is not None:
            try:
                keys = await redis_conn.keys("feonk:lock:app:*")
                return len(keys)
            except Exception:
                pass
        return self.count_active()

    def acquire_lock(self, application_id: str, reviewer_id: str) -> bool:
        now = time.time()
        self.sweep_expired_locks()
        if application_id in self._locks:
            lock = self._locks[application_id]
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

    def sweep_expired_locks(self) -> int:
        now = time.time()
        expired = [app_id for app_id, lock in self._locks.items() if now - lock["timestamp"] >= self.ttl]
        for app_id in expired:
            del self._locks[app_id]
        return len(expired)

    def count_active(self) -> int:
        self.sweep_expired_locks()
        return len(self._locks)

lock_manager = ReviewerLockManager()

@router.get("/queue/health", response_model=QueueHealthResponse)
async def get_queue_health_and_slas(
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session)
):
    """
    Review SLA and Queue Health Monitoring:
    - Tracks age in queue (oldest, SLA warnings, SLA breaches).
    - Auto-sweeps and releases expired reviewer locks.
    - Breaks down pending volumes by queue status.
    """
    expired_released = lock_manager.sweep_expired_locks()
    active_locks = await lock_manager.async_count_active()

    # Query pending applications
    pending_statuses = [
        ApplicationStatus.SUBMITTED,
        ApplicationStatus.IN_REVIEW,
        ApplicationStatus.SENIOR_REVIEW,
        ApplicationStatus.PENDING_SECOND_APPROVAL,
        ApplicationStatus.REQUIRES_INFO,
        ApplicationStatus.SAMPLED_AUDIT,
        ApplicationStatus.ESCALATED
    ]

    stmt = select(Application).where(
        Application.tenant_id == claims.tenant_id,
        Application.status.in_(pending_statuses)
    )
    res = await session.execute(stmt)
    apps = res.scalars().all()

    now = datetime.now(timezone.utc)
    queue_counts = {s.value: 0 for s in pending_statuses}
    oldest_age_sec = 0.0
    sla_warnings = 0 # > 12 hrs (43200s)
    sla_breaches = 0 # > 24 hrs (86400s)

    for app in apps:
        queue_counts[app.status.value] = queue_counts.get(app.status.value, 0) + 1
        ref_time = app.submitted_at or app.created_at
        if ref_time:
            if ref_time.tzinfo is None:
                ref_time = ref_time.replace(tzinfo=timezone.utc)
            age = (now - ref_time).total_seconds()
            if age > oldest_age_sec:
                oldest_age_sec = age
            if age > 86400:
                sla_breaches += 1
            elif age > 43200:
                sla_warnings += 1

    return QueueHealthResponse(
        total_pending_review=len(apps),
        queue_by_status=queue_counts,
        oldest_in_queue_age_seconds=round(oldest_age_sec, 1),
        sla_warning_count=sla_warnings,
        sla_breached_count=sla_breaches,
        active_locks_count=active_locks,
        expired_locks_released=expired_released
    )

@router.post("/{application_id}/lock", response_model=LockStatusResponse)
async def acquire_application_lock(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:decide"))
):
    """
    Acquire reviewer exclusive lock on application to prevent reviewer collisions.
    """
    acquired = await lock_manager.async_acquire_lock(application_id, claims.user_id)
    if not acquired:
        existing = await lock_manager.async_get_lock(application_id) or {}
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

@router.delete("/{application_id}/lock", response_model=LockStatusResponse)
async def release_application_lock(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:decide"))
):
    """
    Release reviewer exclusive lock on application.
    """
    await lock_manager.async_release_lock(application_id, claims.user_id)
    return LockStatusResponse(
        application_id=application_id,
        is_locked=False
    )
