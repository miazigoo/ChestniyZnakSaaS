import asyncio
import smtplib
from email.message import EmailMessage
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.config import Settings, get_settings
from marking_platform.models import EmailNotification
from marking_platform.security import utcnow


class EmailSender(Protocol):
    async def send(self, *, recipient_email: str, subject: str, body_html: str) -> None:
        """Send one HTML email."""


class DisabledEmailSender:
    async def send(self, *, recipient_email: str, subject: str, body_html: str) -> None:
        return None


class SmtpEmailSender:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def send(self, *, recipient_email: str, subject: str, body_html: str) -> None:
        await asyncio.to_thread(
            self._send_sync,
            recipient_email=recipient_email,
            subject=subject,
            body_html=body_html,
        )

    def _send_sync(self, *, recipient_email: str, subject: str, body_html: str) -> None:
        message = EmailMessage()
        message["From"] = f"{self.settings.email_from_name} <{self.settings.email_from}>"
        message["To"] = recipient_email
        message["Subject"] = subject
        message.set_content("Откройте письмо в клиенте с поддержкой HTML.")
        message.add_alternative(body_html, subtype="html")

        smtp_cls = smtplib.SMTP_SSL if self.settings.smtp_use_ssl else smtplib.SMTP
        with smtp_cls(self.settings.smtp_host, self.settings.smtp_port, timeout=15) as smtp:
            if not self.settings.smtp_use_ssl:
                smtp.starttls()
            if self.settings.smtp_user:
                smtp.login(self.settings.smtp_user, self.settings.smtp_password)
            smtp.send_message(message)


def get_email_sender(settings: Settings | None = None) -> EmailSender:
    cfg = settings or get_settings()
    if cfg.email_provider == "disabled":
        return DisabledEmailSender()
    if cfg.email_provider == "smtp":
        return SmtpEmailSender(cfg)
    return DisabledEmailSender()


async def queue_email_notification(
    session: AsyncSession,
    *,
    recipient_email: str,
    kind: str,
    subject: str,
    body_html: str,
    organization_id: UUID | None = None,
    user_id: UUID | None = None,
) -> EmailNotification:
    notification = EmailNotification(
        organization_id=organization_id,
        user_id=user_id,
        kind=kind,
        recipient_email=recipient_email,
        subject=subject,
        body_html=body_html,
        status="pending",
    )
    session.add(notification)
    await session.flush()
    return notification


async def send_pending_email_notifications(
    session: AsyncSession,
    *,
    sender: EmailSender | None = None,
    batch_size: int = 100,
) -> dict[str, int]:
    actual_sender = sender or get_email_sender()
    notifications = list(
        await session.scalars(
            select(EmailNotification)
            .where(EmailNotification.status == "pending")
            .order_by(EmailNotification.created_at.asc())
            .limit(batch_size)
        )
    )
    sent = 0
    failed = 0
    for notification in notifications:
        notification.attempts += 1
        try:
            await actual_sender.send(
                recipient_email=notification.recipient_email,
                subject=notification.subject or "",
                body_html=notification.body_html or "",
            )
        except Exception as exc:
            notification.status = "failed"
            notification.error_message = str(exc)
            failed += 1
        else:
            notification.status = "sent"
            notification.sent_at = utcnow()
            notification.error_message = None
            sent += 1
    await session.commit()
    return {"processed": len(notifications), "sent": sent, "failed": failed}
