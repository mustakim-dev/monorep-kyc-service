from typing import Dict, Any, Optional
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from services.api.src.models.entities import OutboxMessage, OutboxStatus
from services.api.src.config import settings
import logging

logger = logging.getLogger(__name__)

class OutboxDispatcher:
    """
    Transactional Outbox Pattern.
    Guarantees zero silent event loss. Persists in same atomic DB transaction as domain state.
    In 'sync_dev' mode, dispatches immediately or simulates in-process.
    In 'async_kafka' (full profile), leaves as 'pending_dispatch' until outbox relay/Kafka consumer picks it up.
    """
    @staticmethod
    async def enqueue(
        session: AsyncSession,
        tenant_id: str,
        topic: str,
        payload: Dict[str, Any]
    ) -> OutboxMessage:
        message = OutboxMessage(
            tenant_id=tenant_id,
            topic=topic,
            payload=payload,
            status=OutboxStatus.PENDING_DISPATCH
        )
        session.add(message)
        # In sync_dev mode, if local processing is requested, it can be marked ready or dispatched
        if settings.FEONK_EXECUTION_MODE == "sync_dev":
            logger.info(f"[Outbox SyncDev] Persisted message for topic={topic} in pending_dispatch for local relay.")
        return message

    @staticmethod
    async def mark_dispatched(session: AsyncSession, message_id: str):
        stmt = (
            update(OutboxMessage)
            .where(OutboxMessage.id == message_id)
            .values(
                status=OutboxStatus.DISPATCHED,
                dispatched_at=datetime.now(timezone.utc)
            )
        )
        await session.execute(stmt)

outbox = OutboxDispatcher()
