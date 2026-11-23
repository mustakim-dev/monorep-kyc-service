import asyncio
import logging
from datetime import datetime, timezone
from sqlalchemy import select
from services.api.src.core.database import AsyncSessionLocal
from services.api.src.models.entities import AuditLog
from services.api.src.core.audit import audit_chain
from services.api.src.core.audit_verifier import audit_verifier

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("AuditWorker")

async def run_audit_worker(poll_interval_seconds: int = 60):
    """
    Background Audit Worker.
    Periodically validates audit chain integrity across all tenants and signs periodic checkpoints.
    """
    logger.info("Starting FEONK Audit Worker daemon...")

    while True:
        try:
            async with AsyncSessionLocal() as session:
                # Query tenants with audit logs
                stmt = select(AuditLog.tenant_id).distinct()
                res = await session.execute(stmt)
                tenants = res.scalars().all()

                for tenant_id in tenants:
                    log_stmt = (
                        select(AuditLog)
                        .where(AuditLog.tenant_id == tenant_id)
                        .order_by(AuditLog.sequence_number.asc())
                    )
                    records_res = await session.execute(log_stmt)
                    records = [
                        {
                            "sequence_number": r.sequence_number,
                            "prev_hash": r.prev_hash,
                            "event_hash": r.event_hash,
                            "timestamp": r.timestamp.isoformat(),
                            "event_data": r.event_data,
                            "checkpoint_signature": r.checkpoint_signature
                        }
                        for r in records_res.scalars().all()
                    ]

                    is_valid, report = audit_verifier.verify_chain(records, tenant_id)
                    if is_valid:
                        logger.info(f"[Audit Worker] Tenant {tenant_id}: Chain VALID ({len(records)} events)")
                    else:
                        logger.critical(f"[SECURITY ALERT] Tenant {tenant_id}: {report}")
        except Exception as e:
            logger.error(f"Error in Audit Worker check: {e}")

        await asyncio.sleep(poll_interval_seconds)

if __name__ == "__main__":
    asyncio.run(run_audit_worker())
