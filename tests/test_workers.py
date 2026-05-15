from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.models import (
    DeviceActivationCode,
    EmailNotification,
    IdempotencyKey,
    RefreshToken,
    Subscription,
)
from marking_platform.security import new_token, sha256_text, utcnow
from marking_platform.services import billing as billing_service
from marking_platform.services import cleanup as cleanup_service
from marking_platform.services.notifications import (
    EmailSender,
    queue_email_notification,
    send_pending_email_notifications,
)
from tests.test_api_flow import _register


class FakeEmailSender:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send(self, *, recipient_email: str, subject: str, body_html: str) -> None:
        self.sent.append(recipient_email)


async def _plant_subscription(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    *,
    login: str,
) -> tuple[UUID, Subscription]:
    registered = await _register(client, "/api/v1/auth/register-plant", login, "Worker Plant")
    plant_id = UUID(registered["organization"]["id"])
    subscription = await db_session.scalar(
        select(Subscription).where(Subscription.plant_id == plant_id)
    )
    assert subscription is not None
    return plant_id, subscription


@pytest.mark.asyncio
async def test_worker_billing_moves_expired_subscription_through_grace_to_suspended(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    plant_id, subscription = await _plant_subscription(client, db_session, login="worker-expired")
    subscription.status = "active"
    subscription.expires_at = utcnow() - timedelta(minutes=1)
    await db_session.commit()

    first = await billing_service.process_expired_subscriptions(db_session)
    assert first["moved_to_grace"] == 1
    assert subscription.status == "grace_period"

    expired_notification = await db_session.scalar(
        select(EmailNotification).where(
            EmailNotification.organization_id == plant_id,
            EmailNotification.kind.startswith("subscription_expired:"),
        )
    )
    assert expired_notification is not None

    subscription.grace_period_ends_at = utcnow() - timedelta(minutes=1)
    await db_session.commit()
    second = await billing_service.process_expired_subscriptions(db_session)
    assert second["suspended"] == 1
    assert subscription.status == "suspended"


@pytest.mark.asyncio
async def test_worker_billing_queues_expiry_warning_once(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    plant_id, subscription = await _plant_subscription(client, db_session, login="worker-warning")
    subscription.status = "active"
    subscription.expires_at = utcnow() + timedelta(days=7, hours=1)
    await db_session.commit()

    first = await billing_service.send_expiry_warnings(db_session)
    second = await billing_service.send_expiry_warnings(db_session)

    assert first["notifications_queued"] == 1
    assert second["notifications_queued"] == 0
    notification = await db_session.scalar(
        select(EmailNotification).where(
            EmailNotification.organization_id == plant_id,
            EmailNotification.kind.startswith("subscription_expiry_warning_7d:"),
        )
    )
    assert notification is not None


@pytest.mark.asyncio
async def test_cleanup_workers_delete_expired_records(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    registered = await _register(client, "/api/v1/auth/register-plant", "worker-cleanup", "Plant")
    plant_id = UUID(registered["organization"]["id"])
    user_id = UUID(registered["user"]["id"])
    db_session.add(
        RefreshToken(
            user_id=user_id,
            token_hash=sha256_text(new_token()),
            expires_at=utcnow() - timedelta(days=1),
        )
    )
    db_session.add(
        IdempotencyKey(
            organization_id=plant_id,
            key="expired-key",
            request_fingerprint=sha256_text("payload"),
            expires_at=utcnow() - timedelta(days=1),
        )
    )
    db_session.add(
        DeviceActivationCode(
            organization_id=plant_id,
            user_id=user_id,
            code_hash=sha256_text("activation"),
            device_name="TSD",
            role="supplier_tsd_user",
            expires_at=utcnow() - timedelta(days=1),
        )
    )
    await db_session.commit()

    assert await cleanup_service.cleanup_expired_refresh_tokens(db_session) == 1
    assert await cleanup_service.cleanup_expired_idempotency_keys(db_session) == 1
    assert await cleanup_service.cleanup_expired_activation_codes(db_session) == 1


@pytest.mark.asyncio
async def test_notification_worker_sends_pending_email(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    registered = await _register(client, "/api/v1/auth/register-plant", "worker-email", "Plant")
    plant_id = UUID(registered["organization"]["id"])
    notification = await queue_email_notification(
        db_session,
        organization_id=plant_id,
        recipient_email="owner@example.test",
        kind="test",
        subject="Subject",
        body_html="<p>Body</p>",
    )
    await db_session.commit()
    sender: EmailSender = FakeEmailSender()

    result = await send_pending_email_notifications(db_session, sender=sender)

    assert result == {"processed": 2, "sent": 2, "failed": 0}
    assert notification.status == "sent"
