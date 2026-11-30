from fastapi import APIRouter
from services.api.src.api.v1.health import router as health_router
from services.api.src.api.v1.applications import router as applications_router
from services.api.src.api.v1.documents import router as documents_router
from services.api.src.api.v1.verifications import router as verifications_router
from services.api.src.api.v1.risk import router as risk_router
from services.api.src.api.v1.reviews import router as reviews_router
from services.api.src.api.v1.ocr import router as ocr_router
from services.api.src.api.v1.digilocker import router as digilocker_router
from services.api.src.api.v1.fraud import router as fraud_router
from services.api.src.api.v1.business_kyb import router as business_kyb_router
from services.api.src.api.v1.individual_kyc import router as individual_kyc_router
from services.api.src.api.v1.aml_and_periodic import router as aml_periodic_router
from services.api.src.kyb.jurisdiction_policies import router as policies_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(applications_router)
api_router.include_router(documents_router)
api_router.include_router(verifications_router)
api_router.include_router(risk_router)
api_router.include_router(reviews_router)
api_router.include_router(ocr_router)
api_router.include_router(digilocker_router)
api_router.include_router(fraud_router)
api_router.include_router(business_kyb_router)
api_router.include_router(individual_kyc_router)
api_router.include_router(aml_periodic_router)
api_router.include_router(policies_router)
