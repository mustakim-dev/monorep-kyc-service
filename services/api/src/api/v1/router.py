from fastapi import APIRouter
from services.api.src.api.v1.health import router as health_router
from services.api.src.api.v1.applications import router as applications_router
from services.api.src.api.v1.documents import router as documents_router
from services.api.src.api.v1.verifications import router as verifications_router
from services.api.src.api.v1.risk import router as risk_router
from services.api.src.api.v1.reviews import router as reviews_router
from services.api.src.api.v1.ocr import router as ocr_router
from services.api.src.api.v1.digilocker import router as digilocker_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(applications_router)
api_router.include_router(documents_router)
api_router.include_router(verifications_router)
api_router.include_router(risk_router)
api_router.include_router(reviews_router)
api_router.include_router(ocr_router)
api_router.include_router(digilocker_router)
