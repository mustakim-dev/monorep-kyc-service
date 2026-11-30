from starlette.middleware.base import BaseHTTPMiddleware
from fastapi import Request
from fastapi.responses import JSONResponse
import json
import logging
from typing import Optional
import redis.asyncio as aioredis

from services.api.src.config import settings

logger = logging.getLogger(__name__)


class IdempotencyMiddleware(BaseHTTPMiddleware):
    """
    Guarantees mutation idempotency using the 'Idempotency-Key' header.
    Uses Redis for shared multi-replica caching in production with automatic
    graceful fallback to process-local memory when Redis is offline in dev/test.
    """
    def __init__(self, app, ttl_seconds: int = 86400):
        super().__init__(app)
        self.ttl_seconds = ttl_seconds
        self._memory_cache = {}
        self._redis_client: Optional[aioredis.Redis] = None
        self._redis_checked = False

    async def _get_redis(self) -> Optional[aioredis.Redis]:
        if self._redis_client is not None:
            return self._redis_client
        if self._redis_checked and settings.FEONK_ENV != "production":
            return None
        self._redis_checked = True
        try:
            client = aioredis.from_url(
                settings.REDIS_URL,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=0.3,
                socket_timeout=0.3,
            )
            await client.ping()
            self._redis_client = client
            return client
        except Exception:
            return None

    async def _get_cached(self, cache_key: str) -> Optional[dict]:
        redis_conn = await self._get_redis()
        if redis_conn is not None:
            try:
                raw = await redis_conn.get(f"idemp:{cache_key}")
                if raw:
                    data = json.loads(raw)
                    data["_backend"] = "redis"
                    return data
            except Exception:
                pass
        if cache_key in self._memory_cache:
            data = dict(self._memory_cache[cache_key])
            data["_backend"] = "memory"
            return data
        return None

    async def _set_cached(self, cache_key: str, status_code: int, body: dict) -> None:
        payload = {"status_code": status_code, "body": body}
        redis_conn = await self._get_redis()
        if redis_conn is not None:
            try:
                await redis_conn.set(
                    f"idemp:{cache_key}",
                    json.dumps(payload),
                    ex=self.ttl_seconds,
                )
                return
            except Exception:
                pass
        self._memory_cache[cache_key] = payload

    async def dispatch(self, request: Request, call_next):
        if request.method not in ["POST", "PUT", "PATCH"]:
            return await call_next(request)

        idempotency_key = request.headers.get("Idempotency-Key")
        if not idempotency_key:
            return await call_next(request)

        tenant_id = request.headers.get("X-Tenant-ID", "global")
        cache_key = f"{tenant_id}:{request.method}:{request.url.path}:{idempotency_key}"

        cached_data = await self._get_cached(cache_key)
        if cached_data is not None:
            logger.info(f"[Idempotency] Returning cached response for key {idempotency_key}")
            return JSONResponse(
                status_code=cached_data["status_code"],
                content=cached_data["body"],
                headers={
                    "X-Cache-Lookup": "HIT",
                    "X-Idempotency-Backend": cached_data.get("_backend", "memory"),
                },
            )

        response = await call_next(request)

        # Cache successful mutation responses
        if response.status_code in [200, 201, 202]:
            response_body = [section async for section in response.body_iterator]
            response.body_iterator = self._iterate_in_chunks(response_body)
            try:
                parsed_body = json.loads(b"".join(response_body).decode("utf-8"))
                await self._set_cached(cache_key, response.status_code, parsed_body)
            except Exception:
                pass

        return response

    async def _iterate_in_chunks(self, body):
        for chunk in body:
            yield chunk
