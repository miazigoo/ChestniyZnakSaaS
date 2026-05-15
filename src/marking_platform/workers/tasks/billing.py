from uuid import UUID

from sqlalchemy import select

from marking_platform.database import AsyncSessionLocal
from marking_platform.models import Subscription
from marking_platform.services import billing as billing_service
from marking_platform.workers.celery_app import celery_app
from marking_platform.workers.tasks.utils import run_async


@celery_app.task(name="marking_platform.workers.tasks.billing.process_expired_subscriptions")
def process_expired_subscriptions() -> dict[str, int]:
    return run_async(_process_expired_subscriptions())


async def _process_expired_subscriptions() -> dict[str, int]:
    async with AsyncSessionLocal() as session:
        return await billing_service.process_expired_subscriptions(session)


@celery_app.task(name="marking_platform.workers.tasks.billing.send_expiry_warnings")
def send_expiry_warnings() -> dict[str, int]:
    return run_async(_send_expiry_warnings())


async def _send_expiry_warnings() -> dict[str, int]:
    async with AsyncSessionLocal() as session:
        return await billing_service.send_expiry_warnings(session)


@celery_app.task(name="marking_platform.workers.tasks.billing.try_auto_renew")
def try_auto_renew(subscription_id: str) -> str:
    return run_async(_try_auto_renew(UUID(subscription_id)))


async def _try_auto_renew(subscription_id: UUID) -> str:
    async with AsyncSessionLocal() as session:
        subscription = await session.scalar(
            select(Subscription).where(Subscription.id == subscription_id)
        )
        if subscription is None:
            return "subscription_not_found"
        payment = await billing_service.create_recurring_charge(
            session,
            plant_id=subscription.plant_id,
        )
        return str(payment.id)
