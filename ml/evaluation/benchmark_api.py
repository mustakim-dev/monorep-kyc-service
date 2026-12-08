"""
End-to-End API Concurrency Latency Benchmark for POST /api/v1/fraud/score.

Measures full request path (JWT auth + FastAPI validation + feature extraction +
ML inference + rule evaluation + DB persistence) under bounded concurrency and
reports p50, p95, p99 latencies and throughput.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
import uuid
from typing import Any, Dict, List

import numpy as np
from httpx import ASGITransport, AsyncClient

from services.api.src.core.auth import auth_service
from services.api.src.main import app


async def run_api_benchmark(
    total_requests: int = 50,
    concurrency: int = 10,
    warmup_requests: int = 5,
) -> Dict[str, Any]:
    """Run concurrent POST /api/v1/fraud/score benchmark against the FastAPI ASGI app."""
    # ASGITransport does not run lifespan hooks automatically. Match the app's
    # normal startup behavior so the selected database gets the ORM schema.
    from services.api.src.core.database import Base, engine
    import services.api.src.models.entities  # noqa: F401

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    tenant_id = f"tenant_bench_{uuid.uuid4().hex[:8]}"
    token = auth_service.create_jwt_token("bench-client", tenant_id, "API_CLIENT")
    headers = {
        "X-Tenant-ID": tenant_id,
        "Authorization": f"Bearer {token}",
        # Exercise the application without mistaking intentional 429 throttles
        # for API capacity failures. Production ignores this test-only header.
        "X-Test-Rate-Limit": str(total_requests + warmup_requests + 1),
    }

    sem = asyncio.Semaphore(concurrency)
    latencies_ms: List[float] = []
    failures = 0
    status_counts: Dict[str, int] = {}

    async def _one_request(client: AsyncClient, idx: int, record: bool) -> None:
        nonlocal failures
        payload = {
            "transaction_id": f"BENCH_TXN_{idx}_{uuid.uuid4().hex[:6]}",
            "amount": 12500.0 if idx % 5 == 0 else 1450.0,
            "transaction_hour": 2 if idx % 5 == 0 else 14,
            "transaction_frequency": 6 if idx % 5 == 0 else 2,
            "is_new_device": idx % 5 == 0,
            "is_new_location": idx % 10 == 0,
        }
        async with sem:
            t0 = time.perf_counter()
            res = await client.post("/api/v1/fraud/score", json=payload, headers=headers)
            elapsed = (time.perf_counter() - t0) * 1000.0
            if record:
                status_key = str(res.status_code)
                status_counts[status_key] = status_counts.get(status_key, 0) + 1
                if res.status_code == 200:
                    latencies_ms.append(elapsed)
                else:
                    failures += 1

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for w in range(warmup_requests):
            await _one_request(client, w, record=False)

        t_start = time.perf_counter()
        await asyncio.gather(*[_one_request(client, i, record=True) for i in range(total_requests)])
        total_sec = time.perf_counter() - t_start

    arr = np.array(latencies_ms) if latencies_ms else np.array([0.0])
    return {
        "total_requests": total_requests,
        "concurrency": concurrency,
        "rate_limit_override_per_minute": total_requests + warmup_requests + 1,
        "succeeded": len(latencies_ms),
        "failed": failures,
        "status_counts": status_counts,
        "throughput_rps": round(len(latencies_ms) / max(total_sec, 1e-6), 2),
        "p50_ms": round(float(np.percentile(arr, 50)), 2),
        "p95_ms": round(float(np.percentile(arr, 95)), 2),
        "p99_ms": round(float(np.percentile(arr, 99)), 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="FEONK End-to-End Fraud API Latency Benchmark")
    parser.add_argument("--requests", type=int, default=50)
    parser.add_argument("--concurrency", type=int, default=10)
    args = parser.parse_args()
    report = asyncio.run(run_api_benchmark(total_requests=args.requests, concurrency=args.concurrency))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
