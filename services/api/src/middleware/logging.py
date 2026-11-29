import time
import uuid
from starlette.middleware.base import BaseHTTPMiddleware
from fastapi import Request
import logging
from services.api.src.core.metrics import metrics_registry

logger = logging.getLogger("RequestLogger")

class LoggingMiddleware(BaseHTTPMiddleware):
    """
    HTTP Request & Response Logging Middleware with correlation ID, PII scrubbing,
    and real-time Prometheus metrics collection.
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
        duration_sec = time.time() - start_time
        duration_ms = round(duration_sec * 1000, 2)

        # Record Prometheus Metric
        metrics_registry.record_http_request(
            method=request.method,
            endpoint=request.url.path,
            status_code=response.status_code,
            duration_sec=duration_sec
        )

        # Log response status and latency
        logger.info(
            f"Completed Request: {request.method} {request.url.path} -> {response.status_code} ({duration_ms}ms)",
            extra={"correlation_id": correlation_id, "tenant_id": tenant_id}
        )

        response.headers["X-Correlation-ID"] = correlation_id
        return response
