import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional
import redis.asyncio as aioredis
from fastapi import Request, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from services.api.src.config import settings


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Sliding-window API Rate Limiter (Redis primary with in-memory fallback).
    Protects /api/v1/* and /fraud/* endpoints against abuse.
    """
    EXEMPT_PATHS = {
        "/health",
        "/ready",
        "/api/v1/health",
        "/api/v1/ready",
        "/metrics",
        "/docs",
        "/redoc",
        "/openapi.json",
        "/db-docs",
        "/console",
        "/",
        "/favicon.ico",
    }

    def __init__(self, app, requests_per_minute: Optional[int] = None):
        super().__init__(app)
        self.requests_per_minute = requests_per_minute or settings.RATE_LIMIT_PER_MINUTE
        self._memory_windows: Dict[str, Deque[float]] = defaultdict(deque)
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
                socket_connect_timeout=0.2,
                socket_timeout=0.2,
            )
            await client.ping()
            self._redis_client = client
            return client
        except Exception:
            return None

    async def dispatch(self, request: Request, call_next):
        if not settings.RATE_LIMIT_ENABLED or request.url.path in self.EXEMPT_PATHS:
            return await call_next(request)

        limit = int(request.headers.get("X-Test-Rate-Limit") or self.requests_per_minute)
        if settings.FEONK_ENV == "production" and "X-Test-Rate-Limit" in request.headers:
            limit = self.requests_per_minute

        client_ip = request.client.host if request.client else "unknown"
        tenant_id = request.headers.get("X-Tenant-ID", "public")
        bucket_key = f"rl:{tenant_id}:{client_ip}"
        now = time.time()

        count = None
        redis_conn = await self._get_redis()
        if redis_conn is not None:
            try:
                window_key = f"{bucket_key}:{int(now // 60)}"
                count = await redis_conn.incr(window_key)
                if count == 1:
                    await redis_conn.expire(window_key, 65)
            except Exception:
                count = None

        if count is None:
            if len(self._memory_windows) > 5000:
                cutoff_prune = now - 60.0
                stale_keys = [
                    k for k, q in self._memory_windows.items()
                    if not q or q[-1] < cutoff_prune
                ]
                for k in stale_keys:
                    self._memory_windows.pop(k, None)
            dq = self._memory_windows[bucket_key]
            cutoff = now - 60.0
            while dq and dq[0] < cutoff:
                dq.popleft()
            dq.append(now)
            count = len(dq)

        if count > limit:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "detail": "Rate limit exceeded. Please retry after 60 seconds.",
                    "limit_per_minute": limit,
                },
                headers={"Retry-After": "60", "X-RateLimit-Remaining": "0"},
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Remaining"] = str(max(0, limit - count))
        return response
