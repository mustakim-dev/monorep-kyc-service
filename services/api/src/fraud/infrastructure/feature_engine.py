"""
Atomic, Tenant-Scoped Redis Lua Feature Engine with PostgreSQL Rehydration.
Computes 5m/1h/24h transaction counts, 24h rolling amount, failed attempts,
and device/IP activity atomically while deduplicating repeated transaction_ids.
"""
import asyncio
import time
from decimal import Decimal
from typing import Any, Dict, Optional
import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.src.config import settings
from services.api.src.models.entities import CustomerBehaviorProfile, DeviceProfile

# Atomic Lua script: deduplicates by transaction_id, increments rolling counters & TTLs
ATOMIC_FEATURE_LUA = """
local dedup_key = KEYS[1]
local k_5m      = KEYS[2]
local k_1h      = KEYS[3]
local k_24h     = KEYS[4]
local k_amt24h  = KEYS[5]
local k_fail24h = KEYS[6]
local k_dev24h  = KEYS[7]
local k_ip24h   = KEYS[8]

local amount      = tonumber(ARGV[1])
local failed_inc  = tonumber(ARGV[2])
local dedup_ttl   = tonumber(ARGV[3])

local is_new = redis.call('SET', dedup_key, '1', 'NX', 'EX', dedup_ttl)
if not is_new then
    return {
        0,
        tonumber(redis.call('GET', k_5m) or '0'),
        tonumber(redis.call('GET', k_1h) or '0'),
        tonumber(redis.call('GET', k_24h) or '0'),
        tonumber(redis.call('GET', k_amt24h) or '0'),
        tonumber(redis.call('GET', k_fail24h) or '0'),
        tonumber(redis.call('GET', k_dev24h) or '0'),
        tonumber(redis.call('GET', k_ip24h) or '0')
    }
end

local c5m  = redis.call('INCR', k_5m);     if c5m == 1  then redis.call('EXPIRE', k_5m, 300) end
local c1h  = redis.call('INCR', k_1h);     if c1h == 1  then redis.call('EXPIRE', k_1h, 3600) end
local c24h = redis.call('INCR', k_24h);    if c24h == 1 then redis.call('EXPIRE', k_24h, 86400) end
local amt  = redis.call('INCRBYFLOAT', k_amt24h, amount)
if redis.call('TTL', k_amt24h) < 0 then redis.call('EXPIRE', k_amt24h, 86400) end
local fail = tonumber(redis.call('GET', k_fail24h) or '0')
if failed_inc > 0 then
    fail = redis.call('INCRBY', k_fail24h, failed_inc)
    if redis.call('TTL', k_fail24h) < 0 then redis.call('EXPIRE', k_fail24h, 86400) end
end
local dev  = redis.call('INCR', k_dev24h); if dev == 1  then redis.call('EXPIRE', k_dev24h, 86400) end
local ip_c = redis.call('INCR', k_ip24h);  if ip_c == 1 then redis.call('EXPIRE', k_ip24h, 86400) end

return {1, c5m, c1h, c24h, tonumber(amt), fail, dev, ip_c}
"""


class RedisFeatureEngine:
    """
    Production velocity & device/IP counter engine.
    Uses Redis Lua scripts as hot path, PostgreSQL profiles for rehydration,
    and an async-locked in-memory fallback when Redis is unreachable.
    """
    MAX_MEM_ENTRIES = 10000

    def __init__(self):
        self._redis_client: Optional[aioredis.Redis] = None
        self._redis_checked = False
        self._lua_sha: Optional[str] = None
        self._mem_lock = asyncio.Lock()
        self._mem_dedup: Dict[str, float] = {}
        self._mem_counters: Dict[str, Dict[str, Any]] = {}

    def _prune_mem_caches(self, now: float) -> None:
        if len(self._mem_dedup) > self.MAX_MEM_ENTRIES:
            expired = [k for k, ts in self._mem_dedup.items() if (now - ts) >= 86400]
            for k in expired:
                self._mem_dedup.pop(k, None)
            while len(self._mem_dedup) > self.MAX_MEM_ENTRIES:
                self._mem_dedup.pop(next(iter(self._mem_dedup)))
        if len(self._mem_counters) > self.MAX_MEM_ENTRIES:
            while len(self._mem_counters) > self.MAX_MEM_ENTRIES:
                self._mem_counters.pop(next(iter(self._mem_counters)))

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

    async def rehydrate_from_postgres(
        self,
        session: AsyncSession,
        tenant_id: str,
        customer_ref: str,
        device_fingerprint: str,
    ) -> Dict[str, Any]:
        """Load durable baseline counters from PostgreSQL profiles after Redis restart/miss."""
        cust_res = await session.execute(
            select(CustomerBehaviorProfile).where(
                CustomerBehaviorProfile.tenant_id == tenant_id,
                CustomerBehaviorProfile.customer_ref == customer_ref,
            )
        )
        cust = cust_res.scalar_one_or_none()
        dev_res = await session.execute(
            select(DeviceProfile).where(
                DeviceProfile.tenant_id == tenant_id,
                DeviceProfile.device_fingerprint == device_fingerprint,
            )
        )
        dev = dev_res.scalar_one_or_none()
        return {
            "tx_count_5m": cust.tx_count_5m if cust else 0,
            "tx_count_1h": cust.tx_count_1h if cust else 0,
            "tx_count_24h": cust.tx_count_24h if cust else 0,
            "rolling_amount_24h": float(cust.rolling_amount_24h) if cust else 0.0,
            "failed_attempts_24h": cust.failed_attempts_24h if cust else 0,
            "device_tx_count_24h": dev.tx_count_24h if dev else 0,
        }

    async def record_and_get_features(
        self,
        session: Optional[AsyncSession],
        tenant_id: str,
        transaction_id: str,
        customer_ref: str,
        device_fingerprint: str,
        ip_address: str,
        amount: float,
        failed_attempts: int = 0,
    ) -> Dict[str, Any]:
        """Atomically record transaction event counters and return rolling features."""
        prefix = f"feonk:feat:{tenant_id}"
        keys = [
            f"{prefix}:dedup:{transaction_id}",
            f"{prefix}:c:{customer_ref}:5m",
            f"{prefix}:c:{customer_ref}:1h",
            f"{prefix}:c:{customer_ref}:24h",
            f"{prefix}:c:{customer_ref}:amt24h",
            f"{prefix}:c:{customer_ref}:fail24h",
            f"{prefix}:d:{device_fingerprint}:24h",
            f"{prefix}:ip:{ip_address}:24h",
        ]

        redis_conn = await self._get_redis()
        if redis_conn is not None:
            try:
                res = await redis_conn.eval(ATOMIC_FEATURE_LUA, len(keys), *keys, amount, failed_attempts, 86400)
                return {
                    "deduplicated": int(res[0]) == 0,
                    "tx_count_5m": int(res[1]),
                    "tx_count_1h": int(res[2]),
                    "tx_count_24h": int(res[3]),
                    "rolling_amount_24h": round(float(res[4]), 2),
                    "failed_attempts_24h": int(res[5]),
                    "device_tx_count_24h": int(res[6]),
                    "ip_tx_count_24h": int(res[7]),
                    "feature_source": "REDIS_LUA",
                }
            except Exception:
                pass

        # In-memory atomic fallback (rehydrated from PostgreSQL on cold start)
        async with self._mem_lock:
            dedup_k = f"{tenant_id}:{transaction_id}"
            cust_k = f"{tenant_id}:c:{customer_ref}"
            dev_k = f"{tenant_id}:d:{device_fingerprint}"
            ip_k = f"{tenant_id}:ip:{ip_address}"

            if cust_k not in self._mem_counters and session is not None:
                pg_data = await self.rehydrate_from_postgres(session, tenant_id, customer_ref, device_fingerprint)
                self._mem_counters[cust_k] = {
                    "tx_count_5m": pg_data["tx_count_5m"],
                    "tx_count_1h": pg_data["tx_count_1h"],
                    "tx_count_24h": pg_data["tx_count_24h"],
                    "rolling_amount_24h": pg_data["rolling_amount_24h"],
                    "failed_attempts_24h": pg_data["failed_attempts_24h"],
                }
                self._mem_counters.setdefault(dev_k, {"count": pg_data["device_tx_count_24h"]})
                source = "PG_REHYDRATED"
            else:
                self._mem_counters.setdefault(cust_k, {
                    "tx_count_5m": 0, "tx_count_1h": 0, "tx_count_24h": 0,
                    "rolling_amount_24h": 0.0, "failed_attempts_24h": 0,
                })
                self._mem_counters.setdefault(dev_k, {"count": 0})
                source = "MEMORY_FALLBACK"

            self._mem_counters.setdefault(ip_k, {"count": 0})
            c_rec = self._mem_counters[cust_k]
            d_rec = self._mem_counters[dev_k]
            i_rec = self._mem_counters[ip_k]

            now = time.time()
            self._prune_mem_caches(now)
            if dedup_k in self._mem_dedup and (now - self._mem_dedup[dedup_k]) < 86400:
                deduplicated = True
            else:
                self._mem_dedup[dedup_k] = now
                deduplicated = False
                c_rec["tx_count_5m"] += 1
                c_rec["tx_count_1h"] += 1
                c_rec["tx_count_24h"] += 1
                c_rec["rolling_amount_24h"] = round(c_rec["rolling_amount_24h"] + float(amount), 2)
                c_rec["failed_attempts_24h"] += int(failed_attempts)
                d_rec["count"] += 1
                i_rec["count"] += 1

            return {
                "deduplicated": deduplicated,
                "tx_count_5m": c_rec["tx_count_5m"],
                "tx_count_1h": c_rec["tx_count_1h"],
                "tx_count_24h": c_rec["tx_count_24h"],
                "rolling_amount_24h": c_rec["rolling_amount_24h"],
                "failed_attempts_24h": c_rec["failed_attempts_24h"],
                "device_tx_count_24h": d_rec["count"],
                "ip_tx_count_24h": i_rec["count"],
                "feature_source": source,
            }

    async def sync_postgres_profiles(
        self,
        session: AsyncSession,
        tenant_id: str,
        customer_ref: str,
        device_fingerprint: str,
        snapshot: Dict[str, Any],
    ) -> None:
        """Persist latest velocity snapshot into PostgreSQL durable source-of-truth profiles."""
        if snapshot.get("deduplicated"):
            return

        cust_res = await session.execute(
            select(CustomerBehaviorProfile).where(
                CustomerBehaviorProfile.tenant_id == tenant_id,
                CustomerBehaviorProfile.customer_ref == customer_ref,
            )
        )
        cust = cust_res.scalar_one_or_none()
        if not cust:
            cust = CustomerBehaviorProfile(
                tenant_id=tenant_id,
                customer_ref=customer_ref,
                tx_count_5m=snapshot["tx_count_5m"],
                tx_count_1h=snapshot["tx_count_1h"],
                tx_count_24h=snapshot["tx_count_24h"],
                rolling_amount_24h=Decimal(str(snapshot["rolling_amount_24h"])),
                failed_attempts_24h=snapshot["failed_attempts_24h"],
            )
            session.add(cust)
        else:
            cust.tx_count_5m = snapshot["tx_count_5m"]
            cust.tx_count_1h = snapshot["tx_count_1h"]
            cust.tx_count_24h = snapshot["tx_count_24h"]
            cust.rolling_amount_24h = Decimal(str(snapshot["rolling_amount_24h"]))
            cust.failed_attempts_24h = snapshot["failed_attempts_24h"]

        dev_res = await session.execute(
            select(DeviceProfile).where(
                DeviceProfile.tenant_id == tenant_id,
                DeviceProfile.device_fingerprint == device_fingerprint,
            )
        )
        dev = dev_res.scalar_one_or_none()
        if not dev:
            session.add(
                DeviceProfile(
                    tenant_id=tenant_id,
                    device_fingerprint=device_fingerprint,
                    tx_count_24h=snapshot["device_tx_count_24h"],
                    distinct_customers_24h=1,
                )
            )
        else:
            dev.tx_count_24h = snapshot["device_tx_count_24h"]


redis_feature_engine = RedisFeatureEngine()
