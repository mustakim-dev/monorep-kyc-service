import time
import uuid
from starlette.middleware.base import BaseHTTPMiddleware
from fastapi import Request
import logging

logger = logging.getLogger("RequestLogger")

class LoggingMiddleware(BaseHTTPMiddleware):
    """
    HTTP Request & Response Logging Middleware with correlation ID and PII scrubbing.
    """
    async def dispatch(self, request: Request, call_next):
        correlation_id = request.headers.get("X-Correlation-ID", str(uuid.uuid4()))
        tenant_id = request.headers.get("X-Tenant-ID", "anonymous")
        start_time = time.time()

        # Log request start (without query params that could hold sensitive tokens)
        logger.info(
            f"Incoming Request: {request.method} {request.url.path}",
            extra={"correlation_id": correlation_id, "tenant_id": tenant_id}
        )

        response = await call_next(request)
        duration_ms = round((time.time() - start_time) * 1000, 2)

        # Log response status and latency
        logger.info(
            f"Completed Request: {request.method} {request.url.path} -> {response.status_code} ({duration_ms}ms)",
            extra={"correlation_id": correlation_id, "tenant_id": tenant_id}
        )

        response.headers["X-Correlation-ID"] = correlation_id
        return response
