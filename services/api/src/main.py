from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
import logging

from services.api.src.config import settings
from services.api.src.core.database import engine, Base
from services.api.src.middleware.tenant import TenantIsolationMiddleware
from services.api.src.middleware.idempotency import IdempotencyMiddleware
from services.api.src.middleware.logging import LoggingMiddleware
from services.api.src.api.v1.router import api_router
from services.api.src.api.v1.health import router as health_router
from services.api.src.api.v1.console import router as console_router, CONSOLE_HTML

logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Auto-initialize database tables on startup for zero-config testing
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("Database schema initialized successfully.")
    except Exception as e:
        logger.warning(f"Database auto-creation note (connects to external DB in full profile): {e}")
    yield

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="FEONK KYC Backend API — Multi-Tenant KYC/KYB Verification Platform",
    openapi_url="/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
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

# Root health check and developer console
app.include_router(health_router)
app.include_router(console_router)

# Versioned API routes
app.include_router(api_router, prefix=settings.API_V1_STR)

@app.get("/", tags=["Root"], response_class=HTMLResponse)
async def root():
    """
    Renders the interactive testing console directly on root URL.
    """
    return HTMLResponse(content=CONSOLE_HTML)
