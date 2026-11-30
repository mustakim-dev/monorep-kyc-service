import pytest
from datetime import datetime, timezone
from services.api.src.core.outbox_relay import OutboxRelayWorker
from services.api.src.models.entities import OutboxMessage, OutboxStatus
from unittest.mock import AsyncMock, MagicMock

@pytest.mark.asyncio
async def test_outbox_relay_local_dispatch():
    relay = OutboxRelayWorker(batch_size=10, max_retries=3)
    received_events = []

    # Register event listener
    relay.register_handler("kyc.document.ocr.requested", lambda payload: received_events.append(payload))

    # Mock DB session and messages
    mock_msg = OutboxMessage(
        id="msg-001",
        tenant_id="tenant-1",
        topic="kyc.document.ocr.requested",
        payload={"doc_id": "d123"},
        status=OutboxStatus.PENDING_DISPATCH
    )

    mock_session = AsyncMock()
    mock_res = MagicMock()
    mock_res.scalars.return_value.all.return_value = [mock_msg]
    mock_session.execute.return_value = mock_res

    dispatched = await relay.process_batch(mock_session)
    assert dispatched == 1
    assert mock_msg.status == OutboxStatus.DISPATCHED
    assert len(received_events) == 1
    assert received_events[0]["doc_id"] == "d123"

@pytest.mark.asyncio
async def test_outbox_relay_retry_and_failure_resilience():
    relay = OutboxRelayWorker(batch_size=10, max_retries=2)

    # Register failing handler
    def failing_handler(payload):
        raise RuntimeError("Network failure to downstream service")

    relay.register_handler("failing.topic", failing_handler)

    mock_msg = OutboxMessage(
        id="msg-err",
        tenant_id="tenant-1",
        topic="failing.topic",
        payload={"data": "test"},
        status=OutboxStatus.PENDING_DISPATCH,
        retry_count=1
    )

    mock_session = AsyncMock()
    mock_res = MagicMock()
    mock_res.scalars.return_value.all.return_value = [mock_msg]
    mock_session.execute.return_value = mock_res

    dispatched = await relay.process_batch(mock_session)
    assert dispatched == 0 # None successfully dispatched
    assert mock_msg.retry_count == 2
    assert mock_msg.status == OutboxStatus.FAILED
    assert "Network failure" in mock_msg.error_message
    assert len(relay._dlq_events) == 1
    assert relay._dlq_events[0]["dlq_topic"] == "failing.topic.dlq"

    # Verify DLQ replay resets status to PENDING_DISPATCH
    replayed = await relay.replay_dead_letters(mock_session, topic="failing.topic")
    assert replayed == 1
    assert mock_msg.status == OutboxStatus.PENDING_DISPATCH
    assert mock_msg.retry_count == 0
