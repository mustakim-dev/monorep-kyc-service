"""
Reproducible Concurrent KYC Load Test Runner for FEONK.
Measures actual API latency (avg, p50, p95, p99), throughput (KYC/s),
completion time, error rate, and process RSS memory across 1, 25, 100, 250, and 500 concurrent KYCs.
"""
import argparse
import asyncio
import io
import resource
import sys
import time
from typing import Dict, List

from httpx import ASGITransport, AsyncClient
from PIL import Image, ImageDraw

from services.api.src.config import settings
from services.api.src.core.auth import auth_service
from services.api.src.core.database import Base, engine
from services.api.src.core.ocr_engine import ocr_engine
from services.api.src.main import app


def _percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, int(len(sorted_vals) * pct))
    return sorted_vals[idx]


async def _run_single_kyc(ac: AsyncClient, headers: Dict[str, str], idx: int) -> tuple[bool, float]:
    t0 = time.perf_counter()
    try:
        tenant_id = f"tenant_load_{idx}"
        tok = auth_service.create_jwt_token(f"load-tester-{idx}", tenant_id, "API_CLIENT")
        req_headers = {"X-Tenant-ID": tenant_id, "Authorization": f"Bearer {tok}"}
        r1 = await ac.post(
            "/api/v1/applications",
            json={
                "customer_type": "INDIVIDUAL",
                "full_name": f"LOAD USER {idx}",
                "dob": "1990-08-15",
                "tax_id": "ABCDE1234F",
            },
            headers=req_headers,
        )
        if r1.status_code != 201:
            return False, (time.perf_counter() - t0) * 1000.0
        app_id = r1.json()["id"]

        r2 = await ac.post(f"/api/v1/applications/{app_id}/risk-assessment", headers=req_headers)
        if r2.status_code != 200:
            return False, (time.perf_counter() - t0) * 1000.0

        r3 = await ac.get(f"/api/v1/applications/{app_id}/tracking", headers=req_headers)
        if r3.status_code != 200:
            return False, (time.perf_counter() - t0) * 1000.0

        return True, (time.perf_counter() - t0) * 1000.0
    except Exception:
        return False, (time.perf_counter() - t0) * 1000.0


async def run_load_suite(levels: List[int]) -> None:
    settings.RATE_LIMIT_ENABLED = False
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    tok = auth_service.create_jwt_token("load-tester", "tenant_load_bench", "API_CLIENT")
    headers = {"X-Tenant-ID": "tenant_load_bench", "Authorization": f"Bearer {tok}"}

    # Measure single OCR latency
    img = Image.new("RGB", (856, 540), color=(255, 255, 255))
    d = ImageDraw.Draw(img)
    d.text((40, 40), "INCOME TAX DEPARTMENT\nABCDE1234F\nRAHUL KUMAR SHARMA\n15/08/1990", fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    t_ocr0 = time.perf_counter()
    ocr_engine.extract_from_bytes("PAN", buf.getvalue(), filename="pan_load.png")
    ocr_ms = (time.perf_counter() - t_ocr0) * 1000.0
    print(f"OCR_SINGLE_MS={ocr_ms:.1f}")

    print("CONCURRENCY | OK/TOTAL | WALL_S | KYC_PER_S | AVG_MS | P50_MS | P95_MS | P99_MS | ERR_PCT | RSS_MB")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        for n in levels:
            t_wall0 = time.perf_counter()
            results = await asyncio.gather(*[_run_single_kyc(ac, headers, i) for i in range(n)])
            wall_s = time.perf_counter() - t_wall0
            latencies = sorted(ms for _, ms in results)
            ok_count = sum(1 for ok, _ in results if ok)
            err_pct = ((n - ok_count) / max(n, 1)) * 100.0
            rss_bytes = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            rss_mb = rss_bytes / (1024 * 1024) if sys.platform == "darwin" else rss_bytes / 1024.0
            print(
                f"{n:11d} | {ok_count}/{n:<5} | {wall_s:6.3f} | {n / max(wall_s, 1e-6):9.1f} | "
                f"{sum(latencies)/len(latencies):6.1f} | {_percentile(latencies, 0.50):6.1f} | "
                f"{_percentile(latencies, 0.95):6.1f} | {_percentile(latencies, 0.99):6.1f} | "
                f"{err_pct:6.2f}% | {rss_mb:6.1f}"
            )
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--levels", nargs="+", type=int, default=[1, 25, 100, 250, 500])
    args = parser.parse_args()
    asyncio.run(run_load_suite(args.levels))
