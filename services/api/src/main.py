from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse, PlainTextResponse, Response, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.encoders import jsonable_encoder
import logging

from services.api.src.config import settings
from services.api.src.core.database import engine, Base
from services.api.src.core.metrics import metrics_registry
from services.api.src.middleware.tenant import TenantIsolationMiddleware
from services.api.src.middleware.idempotency import IdempotencyMiddleware
from services.api.src.middleware.logging import LoggingMiddleware
from services.api.src.middleware.rate_limit import RateLimitMiddleware
from services.api.src.api.v1.router import api_router
from services.api.src.api.v1.health import router as health_router
from services.api.src.api.v1.console import router as console_router, CONSOLE_HTML
from services.api.src.api.v1.fraud import router as fraud_router
from services.api.src.api.v1.db_docs import router as db_docs_router
from services.api.src.fraud.infrastructure.model_registry import model_registry

logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Fail closed if production is misconfigured with default dev secrets
    settings.validate_production_secrets()

    # Auto-initialize database tables on startup for zero-config testing
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            if "sqlite" in settings.POSTGRES_URL:
                from sqlalchemy import text
                await conn.execute(text("PRAGMA journal_mode=WAL"))
                await conn.execute(text("PRAGMA busy_timeout=30000"))
                res = await conn.execute(text("PRAGMA table_info(fraud_assessments)"))
                existing_cols = {row[1] for row in res.fetchall()}
                for col_name, col_type in {
                    "analyst_label": "VARCHAR(32)",
                    "analyst_feedback_notes": "TEXT",
                    "feedback_by": "VARCHAR(64)",
                    "feedback_at": "DATETIME",
                }.items():
                    if col_name not in existing_cols:
                        await conn.execute(text(f"ALTER TABLE fraud_assessments ADD COLUMN {col_name} {col_type}"))
                ca_res = await conn.execute(text("PRAGMA table_info(compliance_alerts)"))
                ca_cols = {row[1] for row in ca_res.fetchall()}
                if "assigned_to" not in ca_cols:
                    await conn.execute(text("ALTER TABLE compliance_alerts ADD COLUMN assigned_to VARCHAR(64)"))
        logger.info("Database schema initialized successfully.")
    except Exception as e:
        logger.warning(f"Database auto-creation note (connects to external DB in full profile): {e}")

    # Preload ML Fraud Detection Model into memory to guarantee low latency
    try:
        model_registry.load_model()
        logger.info("ML Fraud Detection model preloaded successfully.")
    except Exception as e:
        logger.warning(f"Fraud ML model preload note: {e}")

    yield

    # Graceful shutdown: drain DB connection pool cleanly
    try:
        await engine.dispose()
        logger.info("Database connection pool disposed cleanly on shutdown.")
    except Exception as e:
        logger.warning(f"Shutdown cleanup warning: {e}")

tags_metadata = [
    {
        "name": "KYC / KYB Applications",
        "description": "Lifecycle management of identity verification applications. Supports individual KYC, business KYB, AES-GCM-256 field-level encrypted PII, optimistic version locking, and audited PII decryption.",
    },
    {
        "name": "Direct Government DigiLocker (₹0 / OTP Flow)",
        "description": "Direct MeitY / NeGD Government DigiLocker integration (₹0.00 / call). Supports official OAuth 2.0 PKCE authorization, direct UIDAI Aadhaar 6-digit OTP verification, UIDAI RSA-2048 signature validation, and phone cross-matching.",
    },
    {
        "name": "Document Pipeline & S3 Storage",
        "description": "Secure document intake supporting direct multipart binary uploads and AWS S3 / MinIO presigned PUT URLs with partitioned tenant paths and EICAR antivirus scanning.",
    },
    {
        "name": "AI OCR & Document Forensics",
        "description": "Computer vision OCR engine using Tesseract 5.5 LSTM with auto-margin bounding box cropping, multi-PSM passes, and binary forensic scanners detecting Photoshop, Canva, GIMP, and aspect ratio tampering.",
    },
    {
        "name": "Government Verification Gateways",
        "description": "Multi-provider identity verification gateways: (1) Cashfree PAN Sync REST API, (2) Official Income Tax Department CPC 2.0 SOAP (Service ID 10001), (3) UIDAI Secure QR offline verification, and (4) Paperless Offline e-KYC (XML).",
    },
    {
        "name": "Explainable Risk Engine",
        "description": "0-100 fraud risk scoring pipeline evaluating PEP / sanctions screening, forensic tampering penalties, document mismatches, and compliance routing.",
    },
    {
        "name": "AI Transaction Fraud Detection",
        "description": "Real-time ML-powered transaction fraud probability scoring (`POST /fraud/score` & `/api/v1/fraud/score`) with versioned model artifacts and risk level classification.",
    },
    {
        "name": "Compliance Reviews & Governance",
        "description": "Dual-control operational governance enforcing Separation of Duties (Submitter != Reviewer), 15-minute exclusive reviewer lock leases, Four-Eyes dual approvals on high risk, and 5 granular review actions.",
    },
    {
        "name": "Observability",
        "description": "Prometheus metrics export (`/metrics`) and real-time SLA queue health monitoring (`/api/v1/applications/queue/health`).",
    },
    {
        "name": "Health",
        "description": "Liveness and readiness health checks verifying database connectivity, storage, and Redis cache.",
    },
    {
        "name": "Developer Console",
        "description": "Zero-dependency interactive testing console served at `/console` and root `/`.",
    }
]

app_description = """
# FeonkPay — KYC, KYB & Fraud Detection API

Backend API for multi-tenant identity verification, business KYB, AML screening, configurable fraud rules, and real-time transaction risk scoring.

### Core Capabilities
- **Direct DigiLocker & Aadhaar Offline Flows:** OAuth 2.0 PKCE authorization + live token/e-Aadhaar XML exchange (`DIGILOCKER_PROVIDER_MODE=production|live`), OTP verification, and RSA-2048 offline XML/QR adapters.
- **Dual PAN Gateways:** Cashfree PAN Sync (REST) and Income Tax Department CPC 2.0 (Service ID 10001 SOAP) adapters.
- **OCR & Document Forensics:** Tesseract 5.5 extraction with bounding-box cropping, clean `ocr_status="failed"` handling in production, and binary/EXIF tampering checks.
- **Step Diagnostics & Pending-to-Complete Workflow:** `GET /api/v1/applications/{id}/tracking` and `POST /api/v1/applications/{id}/finalize` persist unfinished applications as pending (`DRAFT`) and report exact `failed_step`, `failure_reason`, and `next_pending_step` before finalizing to `APPROVED` or `REJECTED`.
- **Field-Level Encryption:** AES-GCM-256 encryption at rest for restricted PII with multi-version key rotation (`key_id:v1`).
- **Governance & Dual Control:** Maker-checker separation (`Submitter != Reviewer`), 15-minute exclusive reviewer lock leases, Four-Eyes dual approval on high-risk/PEP cases, and 5 granular review actions.
- **Tamper-Evident Audit Chain & Case PDF:** HMAC-SHA256 hash-chained `audit_logs` (`GET /api/v1/applications/{id}/audit-trail`) and PMLA-compliant Case PDF report (`GET /api/v1/applications/{id}/report.pdf`).
- **Production Hardening:** Sliding-window API rate limiting (`RateLimitMiddleware`), Redis-backed idempotency (`IDEMPOTENCY_TTL_SECONDS=86400`), outbound webhook SSRF IP guard, and tuned PostgreSQL connection pooling (`pool_timeout`, `pool_recycle`).
- **Hybrid ML Fraud & MLOps:** Scikit-Learn scoring (`POST /fraud/score`), configurable Velocity/Geo/Device rules, auto-flagged compliance alerts, and MLflow/Cron weekly retraining.

### Interactive Developer Tools
- **4-Tab Developer Console:** [/console](/console) (also at [/](/))
- **PostgreSQL Schema Reference:** [/db-docs](/db-docs) — 25-table interactive schema & DDL explorer
"""

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description=app_description,
    openapi_tags=tags_metadata,
    openapi_url="/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
    swagger_ui_parameters={
        "defaultModelsExpandDepth": 1,
        "deepLinking": True,
        "displayRequestDuration": True,
        "docExpansion": "list"
    },
    lifespan=lifespan
)

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """
    Format request validation errors consistently without exposing sensitive payloads.
    """
    logger.warning(
        f"Validation Error: {request.method} {request.url.path}"
    )
    return JSONResponse(
        status_code=422,
        content={"detail": jsonable_encoder(exc.errors())}
    )

@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    """
    Global catch-all exception handler preventing stack trace leaks.
    """
    logger.error(
        f"Internal Server Error on {request.method} {request.url.path}: {str(exc)}",
        exc_info=True
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error. Transaction has been safely aborted."}
    )

# CORS configuration (explicit origins; never wildcard with credentials)
allowed_origins = [o.strip() for o in settings.CORS_ALLOWED_ORIGINS.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials="*" not in allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Custom Middlewares
app.add_middleware(LoggingMiddleware)
app.add_middleware(RateLimitMiddleware, requests_per_minute=settings.RATE_LIMIT_PER_MINUTE)
app.add_middleware(IdempotencyMiddleware, ttl_seconds=settings.IDEMPOTENCY_TTL_SECONDS)
app.add_middleware(TenantIsolationMiddleware)

# Root health check, developer console, DB schema docs, and direct /fraud/score endpoint
app.include_router(health_router)
app.include_router(console_router)
app.include_router(db_docs_router)
app.include_router(fraud_router)

# Versioned API routes
app.include_router(api_router, prefix=settings.API_V1_STR)

@app.get("/", tags=["Root"], response_class=HTMLResponse)
async def root():
    """
    Renders the interactive testing console directly on root URL.
    """
    return HTMLResponse(content=CONSOLE_HTML)

@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return Response(status_code=204)

@app.get("/metrics", tags=["Observability"], response_class=PlainTextResponse)
async def get_prometheus_metrics():
    """
    Prometheus scraping endpoint.
    Exports real-time request rates, latencies, KYC application counts,
    review actions, outbox volume, and SLA queue health.
    """
    return PlainTextResponse(
        content=metrics_registry.generate_prometheus_text(),
        media_type="text/plain; version=0.0.4; charset=utf-8"
    )
