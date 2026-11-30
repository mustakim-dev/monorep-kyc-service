import pytest
from httpx import AsyncClient, ASGITransport
from services.api.src.main import app

@pytest.mark.asyncio
async def test_health_check_endpoint():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert data["service"] == "feonk-api"
        assert data["profile"] in ["lite", "full"]


@pytest.mark.asyncio
async def test_readiness_check_endpoint():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get("/ready")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ready"
        assert data["dependencies"]["database"] == "ready"
        assert data["dependencies"]["fraud_ml_model"] == "ready"

@pytest.mark.asyncio
async def test_console_endpoint():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get("/console")
        assert response.status_code == 200
        assert "FEONK KYC" in response.text
        assert "Interactive Operational Testing Console" in response.text

@pytest.mark.asyncio
async def test_metrics_endpoint():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get("/metrics")
        assert response.status_code == 200
        assert "http_requests_total" in response.text
        assert "kyc_applications_total" in response.text
        assert "kyc_queue_pending_cases" in response.text

@pytest.mark.asyncio
async def test_swagger_and_redoc_endpoints():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Test Swagger UI (/docs)
        docs_res = await ac.get("/docs")
        assert docs_res.status_code == 200
        assert "swagger-ui" in docs_res.text.lower()

        # 2. Test ReDoc (/redoc)
        redoc_res = await ac.get("/redoc")
        assert redoc_res.status_code == 200
        assert "redoc" in redoc_res.text.lower()

        # 2B. Test ReDoc-style DB Schema Docs (/db-docs)
        db_docs_res = await ac.get("/db-docs")
        assert db_docs_res.status_code == 200
        assert "FEONK PostgreSQL Database Design" in db_docs_res.text
        assert "fraud_assessments" in db_docs_res.text
        assert "beneficial_owners" in db_docs_res.text
        assert "audit_logs" in db_docs_res.text

        # 3. Test OpenAPI Schema (/openapi.json)
        openapi_res = await ac.get("/openapi.json")
        assert openapi_res.status_code == 200
        openapi_data = openapi_res.json()
        assert "openapi" in openapi_data
        assert openapi_data["info"]["title"] == "FEONK KYC Backend"
        assert "/api/v1/digilocker/request-otp" in openapi_data["paths"]
        assert "/api/v1/digilocker/verify-otp" in openapi_data["paths"]
        assert "/api/v1/applications" in openapi_data["paths"]
        assert "/api/v1/ocr/scan" in openapi_data["paths"]

@pytest.mark.asyncio
async def test_tenant_isolation_middleware_blocks_missing_tenant_header():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # Calling protected endpoint without X-Tenant-ID
        response = await ac.get("/api/v1/applications/some-id")
        assert response.status_code == 400
        assert "Missing required 'X-Tenant-ID' header" in response.json()["detail"]
