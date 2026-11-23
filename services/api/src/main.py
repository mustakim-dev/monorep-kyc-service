from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from services.api.src.config import settings
from services.api.src.middleware.tenant import TenantIsolationMiddleware
from services.api.src.middleware.idempotency import IdempotencyMiddleware
from services.api.src.middleware.logging import LoggingMiddleware
from services.api.src.api.v1.router import api_router
from services.api.src.api.v1.health import router as health_router

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="FEONK KYC Backend API — Multi-Tenant KYC/KYB Verification Platform",
    openapi_url="/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc"
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Custom Middlewares
app.add_middleware(LoggingMiddleware)
app.add_middleware(IdempotencyMiddleware)
app.add_middleware(TenantIsolationMiddleware)

# Root health check endpoint
app.include_router(health_router)

# Versioned API routes
app.include_router(api_router, prefix=settings.API_V1_STR)

@app.get("/", tags=["Root"])
async def root():
    return {
        "project": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "documentation": "/docs",
        "openapi_spec": "/openapi.json"
    }
