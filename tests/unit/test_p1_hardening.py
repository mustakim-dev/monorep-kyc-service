import pytest
from httpx import AsyncClient, ASGITransport

from services.api.src.main import app
from services.api.src.config import settings
from services.api.src.core.security import FieldEncryptor
from services.api.src.core.providers import (
    PanVerificationProvider,
    CashfreePanProvider,
    IncomeTaxDeptSoapPanProvider,
)
from services.api.src.api.v1.reviews import ReviewerLockManager


def test_field_encryptor_multi_version_key_rotation():
    key_v1 = b"1" * 32
    key_v2 = b"2" * 32

    enc_v1 = FieldEncryptor(key_v1, key_version="v1")
    ciphertext_v1 = enc_v1.encrypt("ABCDE1234F")
    assert ciphertext_v1.startswith("v1:")

    # Rotated encryptor with v2 active and v1 in key_ring can decrypt both
    enc_v2 = FieldEncryptor(key_v2, key_version="v2", key_ring={"v1": key_v1, "v2": key_v2})
    ciphertext_v2 = enc_v2.encrypt("XYZPQ9876K")
    assert ciphertext_v2.startswith("v2:")

    assert enc_v2.decrypt(ciphertext_v1) == "ABCDE1234F"
    assert enc_v2.decrypt(ciphertext_v2) == "XYZPQ9876K"

    with pytest.raises(ValueError, match="Unknown encryption key version"):
        enc_v2.decrypt("v99:aaaa:bbbb")


@pytest.mark.asyncio
async def test_reviewer_lock_manager_async_collision_and_release():
    mgr = ReviewerLockManager(lock_ttl_seconds=60)
    assert await mgr.async_acquire_lock("app-p1-1", "rev-a") is True
    assert await mgr.async_acquire_lock("app-p1-1", "rev-b") is False
    assert await mgr.async_release_lock("app-p1-1", "rev-b") is False
    assert await mgr.async_release_lock("app-p1-1", "rev-a") is True
    assert await mgr.async_acquire_lock("app-p1-1", "rev-b") is True


@pytest.mark.asyncio
async def test_providers_fail_closed_in_live_mode_without_credentials(monkeypatch):
    monkeypatch.setattr(settings, "PAN_PROVIDER_API_KEY", None)
    monkeypatch.setattr(settings, "CASHFREE_APP_ID", None)
    monkeypatch.setattr(settings, "CASHFREE_SECRET_KEY", None)

    pan_live = PanVerificationProvider(mode="live")
    res1 = await pan_live.verify({"tax_id": "ABCDE1234F", "full_name": "TEST USER"})
    assert res1.status == "FAILED"
    assert res1.is_valid is False

    cf_live = CashfreePanProvider(mode="live")
    res2 = await cf_live.verify({"tax_id": "ABCDE1234F", "full_name": "TEST USER"})
    assert res2.status == "FAILED"
    assert res2.is_valid is False

    itd_prod = IncomeTaxDeptSoapPanProvider(mode="production")
    res3 = await itd_prod.verify({"tax_id": "ABCDE1234F", "full_name": "TEST USER"})
    assert res3.status == "FAILED"
    assert res3.is_valid is False


@pytest.mark.asyncio
async def test_digilocker_production_mode_fails_closed_without_creds(monkeypatch):
    monkeypatch.setattr(settings, "DIGILOCKER_PROVIDER_MODE", "production")
    monkeypatch.setattr(settings, "DIGILOCKER_CLIENT_ID", None)
    monkeypatch.setattr(settings, "DIGILOCKER_CLIENT_SECRET", None)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.post(
            "/api/v1/digilocker/request-otp",
            json={"aadhaar_number": "2003 1377 4043"},
            headers={"X-Tenant-ID": "tenant_fintech_alpha"},
        )
        assert res.status_code == 503
