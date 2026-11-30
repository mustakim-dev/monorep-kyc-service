import jwt
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Dict, Any
from fastapi import Header, HTTPException, status, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
import hmac

from services.api.src.config import settings
from services.api.src.core.database import get_db_session

class UserClaims(BaseModel):
    user_id: str
    tenant_id: str
    role: str # "TENANT_ADMIN", "REVIEWER", "API_CLIENT", "AUDITOR"
    permissions: List[str] = Field(default_factory=list)

class AuthService:
    """
    Authentication & RBAC management.
    Handles JWT tokens (HS256) and Tenant API Keys with cryptographic verification.
    """
    def __init__(self, secret_key: str):
        self.secret_key = secret_key
        self.algorithm = "HS256"

    def create_jwt_token(
        self,
        user_id: str,
        tenant_id: str,
        role: str,
        permissions: Optional[List[str]] = None,
        expires_delta: Optional[timedelta] = None
    ) -> str:
        now = datetime.now(timezone.utc)
        expire = now + (expires_delta or timedelta(hours=2))
        
        payload = {
            "sub": user_id,
            "tenant_id": tenant_id,
            "role": role,
            "permissions": permissions or self.get_default_permissions_for_role(role),
            "iat": int(now.timestamp()),
            "exp": int(expire.timestamp())
        }
        return jwt.encode(payload, self.secret_key, algorithm=self.algorithm)

    def decode_jwt_token(self, token: str) -> UserClaims:
        try:
            payload = jwt.decode(token, self.secret_key, algorithms=[self.algorithm])
            return UserClaims(
                user_id=payload["sub"],
                tenant_id=payload["tenant_id"],
                role=payload["role"],
                permissions=payload.get("permissions", [])
            )
        except jwt.ExpiredSignatureError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication token has expired"
            )
        except jwt.InvalidTokenError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication token"
            )

    @staticmethod
    def get_default_permissions_for_role(role: str) -> List[str]:
        roles_permissions = {
            "TENANT_ADMIN": [
                "applications:create", "applications:read", "applications:decide",
                "documents:upload", "documents:read", "pii:decrypt", "audit:read"
            ],
            "REVIEWER": [
                "applications:read", "applications:decide", "documents:read", "pii:decrypt"
            ],
            "API_CLIENT": [
                "applications:create", "applications:read", "documents:upload", "documents:read"
            ],
            "AUDITOR": [
                "applications:read", "documents:read", "audit:read"
            ]
        }
        return roles_permissions.get(role, [])

    @staticmethod
    def hash_api_key(api_key: str) -> str:
        return hashlib.sha256(api_key.encode("utf-8")).hexdigest()

auth_service = AuthService(settings.JWT_SECRET)

async def get_current_user(
    authorization: Optional[str] = Header(None),
    x_api_key: Optional[str] = Header(None, alias="X-API-Key"),
    x_tenant_id: Optional[str] = Header(None, alias="X-Tenant-ID"),
    session: AsyncSession = Depends(get_db_session),
) -> UserClaims:
    """
    Extracts authenticated user claims from JWT Bearer or X-API-Key.
    Guarantees that X-Tenant-ID header CANNOT contradict the tenant bound in credentials.
    """
    user_claims: Optional[UserClaims] = None

    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ", 1)[1]
        # Friendly Developer Console test token handler ONLY in development
        if settings.FEONK_ENV == "development" and token.startswith("test_token_"):
            actor = token.replace("test_token_", "")
            role = "REVIEWER" if "reviewer" in actor else "API_CLIENT"
            user_claims = UserClaims(
                user_id=actor,
                tenant_id=x_tenant_id or "tenant-demo-fintech",
                role=role,
                permissions=auth_service.get_default_permissions_for_role(role) + ["pii:decrypt", "applications:read", "applications:create", "applications:decide"]
            )
        else:
            user_claims = auth_service.decode_jwt_token(token)
    elif x_api_key:
        # Format: feonk_{mode}_{tenant_id}_{secret}
        parts = x_api_key.split("_")
        if len(parts) < 4 or parts[0] != "feonk" or parts[1] not in ("live", "sandbox", "test"):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Malformed or invalid X-API-Key"
            )
        from services.api.src.models.entities import ApiKey
        key_hash = auth_service.hash_api_key(x_api_key)
        stmt = select(ApiKey).where(ApiKey.key_hash == key_hash, ApiKey.is_active.is_(True))
        res = await session.execute(stmt)
        api_key_record = res.scalar_one_or_none()
        if not api_key_record or not hmac.compare_digest(api_key_record.key_hash, key_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or revoked X-API-Key"
            )
        if api_key_record.expires_at and api_key_record.expires_at < datetime.now(timezone.utc):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Expired X-API-Key"
            )
        user_claims = UserClaims(
            user_id=f"service-account-{api_key_record.tenant_id}",
            tenant_id=api_key_record.tenant_id,
            role=api_key_record.role,
            permissions=auth_service.get_default_permissions_for_role(api_key_record.role)
        )
    else:
        # Fallback to dev mode if X-Tenant-ID header is present in dev environment
        if settings.FEONK_ENV == "development" and x_tenant_id:
            user_claims = UserClaims(
                user_id="dev-user-001",
                tenant_id=x_tenant_id,
                role="TENANT_ADMIN",
                permissions=auth_service.get_default_permissions_for_role("TENANT_ADMIN")
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing authentication credentials (Bearer token or X-API-Key)"
            )

    # ANTI-SPOOFING CHECK: If caller passes X-Tenant-ID header, it MUST match token's tenant_id
    if x_tenant_id and user_claims.tenant_id != x_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Security Violation: Token tenant '{user_claims.tenant_id}' does not match requested tenant '{x_tenant_id}'"
        )

    return user_claims

def require_role(allowed_roles: List[str]):
    def role_checker(claims: UserClaims = Depends(get_current_user)) -> UserClaims:
        if claims.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied: Role '{claims.role}' is not authorized. Allowed: {allowed_roles}"
            )
        return claims
    return role_checker

def require_permission(permission: str):
    def permission_checker(claims: UserClaims = Depends(get_current_user)) -> UserClaims:
        if permission not in claims.permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied: Missing required permission '{permission}'"
            )
        return claims
    return permission_checker
