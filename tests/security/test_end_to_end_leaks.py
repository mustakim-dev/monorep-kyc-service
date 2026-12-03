import time
import uuid

import pytest

from ml.data.generator import generate_paysim_like_dataset
from ml.training.train import split_entity_disjoint_temporal
from services.api.src.api.v1 import fraud as fraud_api
from services.api.src.core.logging_sanitizer import PIISanitizerFilter
from services.api.src.fraud.infrastructure.feature_engine import RedisFeatureEngine


def test_ml_entity_and_temporal_leakage_prevention():
    df = generate_paysim_like_dataset(n_samples=3000, fraud_rate=0.03, random_state=42)
    train_df, val_df, test_df, stats = split_entity_disjoint_temporal(df)

    assert stats["entity_disjoint_applied"] is True
    assert train_df["timestamp"].max() <= val_df["timestamp"].min()
    assert val_df["timestamp"].max() <= test_df["timestamp"].min()

    train_c = set(train_df["customer_id"])
    val_c = set(val_df["customer_id"])
    test_c = set(test_df["customer_id"])
    assert train_c.isdisjoint(val_c)
    assert train_c.isdisjoint(test_c)
    assert val_c.isdisjoint(test_c)


def test_memory_cache_bounds_prevent_unbounded_growth():
    engine = RedisFeatureEngine()
    engine.MAX_MEM_ENTRIES = 50
    now = time.time()
    for i in range(120):
        engine._mem_dedup[f"t:txn_{i}"] = now - (90000 if i < 40 else 10)
        engine._mem_counters[f"t:c_{i}"] = {"tx_count_1h": 1}

    engine._prune_mem_caches(now)
    assert len(engine._mem_dedup) <= 50
    assert len(engine._mem_counters) <= 50
    assert fraud_api._MAX_POLICY_CACHE_SIZE == 1024


def test_pii_log_redaction_prevents_leakage():
    raw = "User PAN ABCDE1234F, Aadhaar 1234 5678 9012, email alice.demo@feonk.io failed check."
    scrubbed = PIISanitizerFilter.sanitize_message(raw)
    assert "ABCDE1234F" not in scrubbed
    assert "1234 5678 9012" not in scrubbed
    assert "alice.demo@feonk.io" not in scrubbed
    assert "[REDACTED_PAN]" in scrubbed
    assert "[REDACTED_AADHAAR]" in scrubbed
    assert "[REDACTED_EMAIL]" in scrubbed


@pytest.mark.asyncio
async def test_auto_train_error_does_not_leak_internal_exception(monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from services.api.src.core.auth import auth_service
    from services.api.src.main import app

    def _boom(*args, **kwargs):
        raise OSError("/internal/secret/path/credentials.json missing")

    monkeypatch.setattr(fraud_api, "run_auto_training_with_registry", _boom)

    tenant_id = f"tenant_leak_{uuid.uuid4().hex[:8]}"
    token = auth_service.create_jwt_token("admin-leak-test", tenant_id, "TENANT_ADMIN")
    headers = {"X-Tenant-ID": tenant_id, "Authorization": f"Bearer {token}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.post(
            "/api/v1/fraud/model/auto-train",
            json={"min_total_samples": 500, "n_synthetic_samples": 500},
            headers=headers,
        )
        assert res.status_code == 500
        detail = res.json()["detail"]
        assert "/internal/secret/path" not in detail
        assert detail == "Auto-training execution failed."
