import pytest
from datetime import timedelta
from fastapi import HTTPException
from services.api.src.core.auth import auth_service, AuthService

def test_jwt_generation_and_decoding():
    token = auth_service.create_jwt_token(
        user_id="user-123",
        tenant_id="tenant-alpha",
        role="TENANT_ADMIN"
    )
    assert token is not None
    claims = auth_service.decode_jwt_token(token)
    assert claims.user_id == "user-123"
    assert claims.tenant_id == "tenant-alpha"
    assert claims.role == "TENANT_ADMIN"
    assert "applications:create" in claims.permissions
    assert "pii:decrypt" in claims.permissions

def test_jwt_expired_token_raises_401():
    # Create token expired 1 second ago
    token = auth_service.create_jwt_token(
        user_id="user-123",
        tenant_id="tenant-alpha",
        role="REVIEWER",
        expires_delta=timedelta(seconds=-1)
    )
    with pytest.raises(HTTPException) as exc:
        auth_service.decode_jwt_token(token)
    assert exc.value.status_code == 401
    assert "expired" in exc.value.detail.lower()

def test_jwt_forged_token_signature_rejected():
    attacker_auth = AuthService("attacker_secret_key_12345678901234567890")
    forged_token = attacker_auth.create_jwt_token(
        user_id="hacker",
        tenant_id="tenant-victim",
        role="TENANT_ADMIN"
    )
    with pytest.raises(HTTPException) as exc:
        auth_service.decode_jwt_token(forged_token)
    assert exc.value.status_code == 401
    assert "invalid" in exc.value.detail.lower()

def test_rbac_default_permissions_isolation():
    reviewer_perms = auth_service.get_default_permissions_for_role("REVIEWER")
    assert "applications:decide" in reviewer_perms
    assert "applications:create" not in reviewer_perms # Reviewer cannot create submissions

    client_perms = auth_service.get_default_permissions_for_role("API_CLIENT")
    assert "applications:create" in client_perms
    assert "applications:decide" not in client_perms # API client cannot approve applications
