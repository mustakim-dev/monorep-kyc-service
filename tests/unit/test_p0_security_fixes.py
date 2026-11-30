import pytest
from httpx import AsyncClient, ASGITransport

from services.api.src.main import app
from services.api.src.config import settings, Settings
from services.api.src.core.auth import auth_service
from tests.conftest import TestSessionLocal
from services.api.src.core.storage import storage_service
from services.api.src.models.entities import ApiKey


@pytest.mark.asyncio
async def test_test_token_rejected_in_production(monkeypatch):
    monkeypatch.setattr(settings, "FEONK_ENV", "production")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.get(
            "/api/v1/applications/queue/health",
            headers={
                "Authorization": "Bearer test_token_reviewer_1",
                "X-Tenant-ID": "tenant_alpha",
            },
        )
        assert res.status_code == 401


@pytest.mark.asyncio
async def test_forged_and_revoked_api_key_rejected_and_valid_accepted():
    valid_key = "feonk_live_tenant_api_test_supersecret999"
    revoked_key = "feonk_live_tenant_api_test_revoked888"

    async with TestSessionLocal() as session:
        session.add(
            ApiKey(
                tenant_id="tenant_api_test",
                key_prefix="feonk_live_tenant_api_test",
                key_hash=auth_service.hash_api_key(valid_key),
                role="API_CLIENT",
                is_active=True,
            )
        )
        session.add(
            ApiKey(
                tenant_id="tenant_api_test",
                key_prefix="feonk_live_tenant_api_test",
                key_hash=auth_service.hash_api_key(revoked_key),
                role="API_CLIENT",
                is_active=False,
            )
        )
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Forged unregistered key must fail with 401
        res_forged = await ac.get(
            "/api/v1/applications/queue/health",
            headers={
                "X-API-Key": "feonk_live_tenant_api_test_forged123",
                "X-Tenant-ID": "tenant_api_test",
            },
        )
        assert res_forged.status_code == 401

        # 2. Revoked key must fail with 401
        res_revoked = await ac.get(
            "/api/v1/applications/queue/health",
            headers={
                "X-API-Key": revoked_key,
                "X-Tenant-ID": "tenant_api_test",
            },
        )
        assert res_revoked.status_code == 401

        # 3. Valid registered key succeeds
        res_valid = await ac.get(
            "/api/v1/applications/queue/health",
            headers={
                "X-API-Key": valid_key,
                "X-Tenant-ID": "tenant_api_test",
            },
        )
        assert res_valid.status_code == 200


def test_production_secrets_validation_fails_closed():
    prod_settings = Settings(FEONK_ENV="production")
    with pytest.raises(RuntimeError, match="FATAL SECURITY ERROR"):
        prod_settings.validate_production_secrets()


def test_storage_blocks_path_traversal_and_roundtrips():
    with pytest.raises(ValueError):
        storage_service.build_object_key("../evil", "app1", "doc1", "pan.jpg")
    with pytest.raises(ValueError):
        storage_service.build_object_key("tenant_a", "app1", "doc1", "../secret.txt")
    with pytest.raises(ValueError):
        storage_service.save_bytes("../../etc/passwd", b"bad")

    key = storage_service.build_object_key("tenant_safe", "app_safe", "doc_safe", "pan.txt")
    storage_service.save_bytes(key, b"safe-bytes")
    assert storage_service.get_bytes(key) == b"safe-bytes"


@pytest.mark.asyncio
async def test_idempotency_isolated_by_path():
    token = auth_service.create_jwt_token("user-1", "tenant_idemp_path", "TENANT_ADMIN")
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Tenant-ID": "tenant_idemp_path",
        "Idempotency-Key": "shared-key-001",
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res1 = await ac.post(
            "/api/v1/applications",
            json={"full_name": "Test User", "dob": "1990-01-01", "tax_id": "ABCDE1234F"},
            headers=headers,
        )
        assert res1.status_code == 201
        app_id = res1.json()["id"]

        # Same Idempotency-Key on a DIFFERENT path must NOT return the /applications cached response
        res2 = await ac.post(
            f"/api/v1/kyc/{app_id}/consents",
            json={"purpose": "CKYCR_RETRIEVAL", "notice_version": "v1"},
            headers=headers,
        )
        assert res2.status_code == 201
        assert "consent_id" in res2.json()


@pytest.mark.asyncio
async def test_cross_tenant_application_read_blocked():
    token_a = auth_service.create_jwt_token("user-a", "tenant_alpha_iso", "TENANT_ADMIN")
    token_b = auth_service.create_jwt_token("user-b", "tenant_beta_iso", "TENANT_ADMIN")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        create_res = await ac.post(
            "/api/v1/applications",
            json={"full_name": "Alice Iso", "dob": "1992-05-05", "tax_id": "ABCDE1234F"},
            headers={"Authorization": f"Bearer {token_a}", "X-Tenant-ID": "tenant_alpha_iso"},
        )
        assert create_res.status_code == 201
        app_id = create_res.json()["id"]

        # Tenant B attempts to read Tenant A's application
        read_res = await ac.get(
            f"/api/v1/applications/{app_id}",
            headers={"Authorization": f"Bearer {token_b}", "X-Tenant-ID": "tenant_beta_iso"},
        )
        assert read_res.status_code == 404
