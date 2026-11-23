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
async def test_console_endpoint():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get("/console")
        assert response.status_code == 200
        assert "FEONK KYC" in response.text
        assert "Interactive Operational Testing Console" in response.text

@pytest.mark.asyncio
async def test_tenant_isolation_middleware_blocks_missing_tenant_header():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # Calling protected endpoint without X-Tenant-ID
        response = await ac.get("/api/v1/applications/some-id")
        assert response.status_code == 400
        assert "Missing required 'X-Tenant-ID' header" in response.json()["detail"]
