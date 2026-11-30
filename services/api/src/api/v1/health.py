from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
import redis.asyncio as aioredis

from services.api.src.config import settings
from services.api.src.core.database import get_db_session
from services.api.src.fraud.infrastructure.model_registry import model_registry

router = APIRouter(tags=["Health & Diagnostics"])


@router.get("/health")
async def health_check():
    """
    Liveness check endpoint reporting profile ('lite' | 'full'), execution mode, and service status.
    """
    return {
        "status": "healthy",
        "service": "feonk-api",
        "version": settings.VERSION,
        "profile": settings.FEONK_PROFILE,
        "execution_mode": settings.FEONK_EXECUTION_MODE,
        "capabilities": {
            "kafka_enabled": settings.FEONK_PROFILE == "full",
            "lite_mode_reliable_outbox": True,
            "field_encryption_active": True,
            "audit_hash_chain_active": True,
            "fraud_ml_engine_active": True,
        }
    }


@router.get("/ready")
async def readiness_check(session: AsyncSession = Depends(get_db_session)):
    """
    Dependency-aware readiness check verifying:
    1. Database connectivity (SELECT 1)
    2. Preloaded Fraud ML model availability
    3. Redis reachability (optional in lite mode, required in full profile)
    """
    dependencies = {}
    is_ready = True

    # 1. Database check
    try:
        await session.execute(text("SELECT 1"))
        dependencies["database"] = "ready"
    except Exception:
        dependencies["database"] = "unavailable"
        is_ready = False

    # 2. Fraud ML Model check
    try:
        model_registry.get_model()
        dependencies["fraud_ml_model"] = "ready"
    except Exception:
        dependencies["fraud_ml_model"] = "unavailable"
        is_ready = False

    # 3. Redis check
    try:
        r_client = aioredis.from_url(
            settings.REDIS_URL, socket_connect_timeout=0.3, socket_timeout=0.3
        )
        await r_client.ping()
        await r_client.aclose()
        dependencies["redis"] = "ready"
    except Exception:
        dependencies["redis"] = "degraded_memory_fallback"
        if settings.FEONK_PROFILE == "full":
            is_ready = False

    status_code = status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ready" if is_ready else "not_ready",
            "service": "feonk-api",
            "profile": settings.FEONK_PROFILE,
            "dependencies": dependencies,
        },
    )
