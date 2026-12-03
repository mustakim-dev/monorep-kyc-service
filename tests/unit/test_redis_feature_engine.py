import asyncio
import uuid
import pytest
from decimal import Decimal
from sqlalchemy import select

from services.api.src.core.database import AsyncSessionLocal, Base, engine as db_engine
from services.api.src.fraud.infrastructure.feature_engine import RedisFeatureEngine, ATOMIC_FEATURE_LUA
from services.api.src.models.entities import CustomerBehaviorProfile, DeviceProfile


@pytest.mark.asyncio
async def test_feature_engine_dedup_concurrency_and_pg_rehydration():
    async with db_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    engine = RedisFeatureEngine()
    tenant = f"tenant_lua_{uuid.uuid4().hex[:8]}"

    async with AsyncSessionLocal() as session:
        # 1. Seed durable PG profile to simulate Redis restart / cold miss rehydration
        session.add(
            CustomerBehaviorProfile(
                tenant_id=tenant,
                customer_ref="cust_rehyd_1",
                tx_count_5m=3,
                tx_count_1h=5,
                tx_count_24h=10,
                rolling_amount_24h=Decimal("25000.00"),
                failed_attempts_24h=1,
            )
        )
        session.add(
            DeviceProfile(
                tenant_id=tenant,
                device_fingerprint="dev_rehyd_1",
                tx_count_24h=7,
                distinct_customers_24h=1,
            )
        )
        await session.commit()

        # 2. First call rehydrates from PG and increments cleanly
        snap1 = await engine.record_and_get_features(
            session=session,
            tenant_id=tenant,
            transaction_id="tx_lua_001",
            customer_ref="cust_rehyd_1",
            device_fingerprint="dev_rehyd_1",
            ip_address="103.1.2.3",
            amount=1500.0,
            failed_attempts=1,
        )
        assert snap1["deduplicated"] is False
        assert snap1["feature_source"] in ("PG_REHYDRATED", "REDIS_LUA")
        assert snap1["tx_count_5m"] == 4
        assert snap1["tx_count_24h"] == 11
        assert snap1["rolling_amount_24h"] == 26500.0
        assert snap1["failed_attempts_24h"] == 2
        assert snap1["device_tx_count_24h"] == 8

        # 3. Duplicate transaction_id must NOT double-count
        snap_dup = await engine.record_and_get_features(
            session=session,
            tenant_id=tenant,
            transaction_id="tx_lua_001",
            customer_ref="cust_rehyd_1",
            device_fingerprint="dev_rehyd_1",
            ip_address="103.1.2.3",
            amount=1500.0,
            failed_attempts=1,
        )
        assert snap_dup["deduplicated"] is True
        assert snap_dup["tx_count_24h"] == 11
        assert snap_dup["rolling_amount_24h"] == 26500.0

        # 4. Concurrent distinct transactions increment atomically without lost updates
        results = await asyncio.gather(
            *[
                engine.record_and_get_features(
                    session=session,
                    tenant_id=tenant,
                    transaction_id=f"tx_conc_{i}",
                    customer_ref="cust_conc",
                    device_fingerprint="dev_conc",
                    ip_address="103.9.9.9",
                    amount=100.0,
                )
                for i in range(10)
            ]
        )
        assert len(results) == 10
        assert max(r["tx_count_24h"] for r in results) == 10
        assert max(r["rolling_amount_24h"] for r in results) == 1000.0

        # 5. Sync back to PG profiles
        await engine.sync_postgres_profiles(session, tenant, "cust_rehyd_1", "dev_rehyd_1", snap1)
        await session.commit()
        prof = (
            await session.execute(
                select(CustomerBehaviorProfile).where(
                    CustomerBehaviorProfile.tenant_id == tenant,
                    CustomerBehaviorProfile.customer_ref == "cust_rehyd_1",
                )
            )
        ).scalar_one()
        assert prof.tx_count_24h == 11


@pytest.mark.asyncio
async def test_feature_engine_redis_lua_path_and_timeout_fallback():
    class _FakeRedis:
        def __init__(self, fail: bool = False):
            self.fail = fail
            self.eval_calls = 0

        async def eval(self, script, numkeys, *args):
            self.eval_calls += 1
            if self.fail:
                raise TimeoutError("Redis timeout")
            assert script == ATOMIC_FEATURE_LUA
            assert numkeys == 8
            return [1, 2, 3, 4, 5000.5, 1, 2, 2]

    # Redis Lua happy path
    eng = RedisFeatureEngine()
    fake = _FakeRedis(fail=False)
    eng._redis_client = fake
    snap = await eng.record_and_get_features(None, "t1", "tx1", "c1", "d1", "1.2.3.4", 500.0, 1)
    assert fake.eval_calls == 1
    assert snap["feature_source"] == "REDIS_LUA"
    assert snap["tx_count_5m"] == 2
    assert snap["rolling_amount_24h"] == 5000.5

    # Redis timeout gracefully falls back to memory without failing scoring
    eng_fail = RedisFeatureEngine()
    eng_fail._redis_client = _FakeRedis(fail=True)
    snap_fb = await eng_fail.record_and_get_features(None, "t1", "tx2", "c1", "d1", "1.2.3.4", 250.0, 0)
    assert snap_fb["feature_source"] == "MEMORY_FALLBACK"
    assert snap_fb["tx_count_5m"] == 1
