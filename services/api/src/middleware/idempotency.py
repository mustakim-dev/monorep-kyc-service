from starlette.middleware.base import BaseHTTPMiddleware
from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
import json
import logging

logger = logging.getLogger(__name__)

class IdempotencyMiddleware(BaseHTTPMiddleware):
    """
    Guarantees mutation idempotency using the 'Idempotency-Key' header.
    In-memory / Redis cache to avoid duplicate processing of requests (e.g. decision submissions, applications).
    """
    def __init__(self, app):
        super().__init__(app)
        # In-memory store for dev/lite; Redis backed in production
        self._cache = {}

    async def dispatch(self, request: Request, call_next):
        if request.method not in ["POST", "PUT", "PATCH"]:
            return await call_next(request)

        idempotency_key = request.headers.get("Idempotency-Key")
        if not idempotency_key:
            return await call_next(request)

        tenant_id = request.headers.get("X-Tenant-ID", "global")
        cache_key = f"{tenant_id}:{idempotency_key}"

        if cache_key in self._cache:
            cached_data = self._cache[cache_key]
            logger.info(f"[Idempotency] Returning cached response for key {idempotency_key}")
            return JSONResponse(
                status_code=cached_data["status_code"],
                content=cached_data["body"],
                headers={"X-Cache-Lookup": "HIT"}
            )

        response = await call_next(request)

        # Cache successful responses
        if response.status_code in [200, 201, 202]:
            response_body = [section async for section in response.body_iterator]
            response.body_iterator = self._iterate_in_chunks(response_body)
            try:
                parsed_body = json.loads(b"".join(response_body).decode("utf-8"))
                self._cache[cache_key] = {
                    "status_code": response.status_code,
                    "body": parsed_body
                }
            except Exception:
                pass

        return response

    async def _iterate_in_chunks(self, body):
        for chunk in body:
            yield chunk
