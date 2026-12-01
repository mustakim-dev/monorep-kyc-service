import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.src.config import settings
from services.api.src.models.entities import WebhookEndpoint, WebhookDelivery
from services.api.src.core.security import encryptor
from services.api.src.core.webhooks import webhook_signer

logger = logging.getLogger("NotificationDispatcher")


def send_compliance_email_alert(subject: str, body: str) -> bool:
    """Optional SMTP email notification when SMTP_ENABLED=true."""
    if not settings.SMTP_ENABLED or not settings.COMPLIANCE_ALERT_EMAIL:
        return False
    import smtplib
    from email.message import EmailMessage

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.SMTP_USER or "alerts@feonkpay.local"
    msg["To"] = settings.COMPLIANCE_ALERT_EMAIL
    msg.set_content(body)
    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=5) as server:
            if settings.SMTP_USER and settings.SMTP_PASSWORD:
                server.starttls()
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)
        return True
    except Exception as exc:
        logger.warning(f"SMTP compliance alert failed: {exc}")
        return False


async def dispatch_compliance_webhooks(
    session: AsyncSession,
    tenant_id: str,
    event_type: str,
    payload: Dict[str, Any],
    http_client: Optional[httpx.AsyncClient] = None,
) -> int:
    """
    Delivers HMAC-SHA256 signed webhook notifications to all active tenant WebhookEndpoints
    subscribed to `event_type` and records each attempt in `webhook_deliveries`.
    """
    res = await session.execute(
        select(WebhookEndpoint).where(
            WebhookEndpoint.tenant_id == tenant_id,
            WebhookEndpoint.is_active.is_(True),
        )
    )
    endpoints = list(res.scalars().all())
    if not endpoints:
        return 0

    delivered_count = 0
    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=5.0)
    try:
        for ep in endpoints:
            subscribed = ep.event_types or []
            if "*" not in subscribed and event_type not in subscribed:
                continue

            secret = encryptor.decrypt(ep.encrypted_signing_secret) or ""
            signature = webhook_signer.sign_payload(payload, secret)
            delivery = WebhookDelivery(
                tenant_id=tenant_id,
                endpoint_id=ep.id,
                event_type=event_type,
                payload=payload,
                status="PENDING",
                attempt_count=1,
            )
            session.add(delivery)

            try:
                resp = await client.post(
                    ep.url,
                    json={"event_type": event_type, "data": payload},
                    headers={
                        "Content-Type": "application/json",
                        "X-Feonk-Signature": signature,
                        "X-Tenant-ID": tenant_id,
                    },
                )
                delivery.http_status = resp.status_code
                if 200 <= resp.status_code < 300:
                    delivery.status = "DELIVERED"
                    delivery.delivered_at = datetime.now(timezone.utc)
                    delivered_count += 1
                else:
                    delivery.status = "FAILED"
                    delivery.last_error = f"HTTP {resp.status_code}"
            except Exception as exc:
                delivery.status = "FAILED"
                delivery.last_error = str(exc)[:500]
                logger.warning(f"Webhook delivery failed for endpoint {ep.id}: {exc}")

        await session.commit()
    finally:
        if owns_client:
            await client.aclose()

    return delivered_count
