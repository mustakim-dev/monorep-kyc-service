import httpx
import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import text

from services.api.src.main import app
from services.api.src.core.auth import auth_service
from services.api.src.core.notification_dispatcher import dispatch_compliance_webhooks
from services.api.src.core.webhooks import webhook_signer
from services.api.src.core.security import encryptor
from services.api.src.models.entities import WebhookEndpoint
from tests.conftest import TestSessionLocal


@pytest.mark.asyncio
async def test_compliance_webhook_registration_and_hmac_delivery():
    token = auth_service.create_jwt_token("admin-wh", "tenant_wh_test", "TENANT_ADMIN")
    headers = {"Authorization": f"Bearer {token}", "X-Tenant-ID": "tenant_wh_test"}
    secret = "super_secret_webhook_key_1234"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        reg_res = await ac.post(
            "/api/v1/fraud/webhooks",
            json={
                "url": "https://compliance.feonkpay.example/hooks/fraud",
                "event_types": ["fraud.high_risk.flagged"],
                "signing_secret": secret,
            },
            headers=headers,
        )
        assert reg_res.status_code == 201

        list_res = await ac.get("/api/v1/fraud/webhooks", headers=headers)
        assert list_res.status_code == 200
        assert len(list_res.json()) == 1

    captured = {}

    def mock_handler(request: httpx.Request) -> httpx.Response:
        captured["sig"] = request.headers.get("X-Feonk-Signature")
        captured["body"] = request.content
        return httpx.Response(200, json={"received": True})

    payload = {"alert_id": "alert-1", "transaction_id": "txn-999", "severity": "HIGH"}
    async with TestSessionLocal() as session:
        async with httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)) as mock_client:
            count = await dispatch_compliance_webhooks(
                session=session,
                tenant_id="tenant_wh_test",
                event_type="fraud.high_risk.flagged",
                payload=payload,
                http_client=mock_client,
            )
            assert count == 1

    assert webhook_signer.verify_signature(payload, captured["sig"], secret) is True

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        deliv_res = await ac.get("/api/v1/fraud/webhooks/deliveries", headers=headers)
        assert deliv_res.status_code == 200
        deliveries = deliv_res.json()
        assert len(deliveries) == 1
        assert deliveries[0]["status"] == "DELIVERED"
        assert deliveries[0]["http_status"] == 200


def test_alembic_migrations_001_to_005_upgrade_cleanly(tmp_path, monkeypatch):
    from alembic.config import Config
    from alembic import command

    db_file = tmp_path / "alembic_verify.db"
    monkeypatch.setenv("POSTGRES_URL", f"sqlite+aiosqlite:///{db_file}")

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{db_file}")
    command.upgrade(cfg, "head")

    import sqlite3
    conn = sqlite3.connect(str(db_file))
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    assert "applications" in tables
    assert "api_keys" in tables
    assert "fraud_rules" in tables
    assert "compliance_alerts" in tables
    assert "webhook_deliveries" in tables


def test_smtp_compliance_email_alert_dispatch(monkeypatch):
    import smtplib
    from services.api.src.config import settings
    from services.api.src.core.notification_dispatcher import send_compliance_email_alert

    sent_messages = []

    class DummySMTP:
        def __init__(self, host, port, timeout=5):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def send_message(self, msg):
            sent_messages.append(msg)

    monkeypatch.setattr(settings, "SMTP_ENABLED", True)
    monkeypatch.setattr(settings, "COMPLIANCE_ALERT_EMAIL", "compliance@feonkpay.example")
    monkeypatch.setattr(smtplib, "SMTP", DummySMTP)

    ok = send_compliance_email_alert("[FEONK HIGH] Alert", "Transaction flagged for review.")
    assert ok is True
    assert len(sent_messages) == 1
    assert sent_messages[0]["To"] == "compliance@feonkpay.example"
