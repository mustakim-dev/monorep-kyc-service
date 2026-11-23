from fastapi import APIRouter
from services.api.src.config import settings

router = APIRouter(tags=["Health & Diagnostics"])

@router.get("/health")
async def health_check():
    """
    Health check endpoint reporting profile ('lite' | 'full'), execution mode, and service status.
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
        }
    }
