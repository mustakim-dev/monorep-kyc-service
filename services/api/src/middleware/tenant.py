from starlette.middleware.base import BaseHTTPMiddleware
from fastapi import Request, status
from fastapi.responses import JSONResponse
from typing import Optional
import contextvars

# Context variable holding the verified tenant_id for the current request
tenant_context: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("tenant_context", default=None)

def get_current_tenant() -> str:
    tenant = tenant_context.get()
    if not tenant:
        raise ValueError("Tenant context missing or unauthorized")
    return tenant

class TenantIsolationMiddleware(BaseHTTPMiddleware):
    """
    Enforces multi-tenant boundary.
    Extracts X-Tenant-ID header (or JWT claim in production) and binds to contextvars.
    Bypasses health checks and public OpenAPI documentation routes.
    """
    async def dispatch(self, request: Request, call_next):
        # Exclude public and operational paths
        if request.url.path in ["/health", "/docs", "/openapi.json", "/redoc", "/", "/console"]:
            return await call_next(request)

        tenant_id = request.headers.get("X-Tenant-ID")
        if not tenant_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={"detail": "Missing required 'X-Tenant-ID' header"}
            )

        token = tenant_context.set(tenant_id)
        try:
            response = await call_next(request)
            response.headers["X-Tenant-ID"] = tenant_id
            return response
        finally:
            tenant_context.reset(token)
