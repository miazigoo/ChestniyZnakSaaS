from marking_platform.database import AsyncSessionLocal
from marking_platform.services import notifications as notification_service
from marking_platform.workers.celery_app import celery_app
from marking_platform.workers.tasks.utils import run_async


@celery_app.task(
    name="marking_platform.workers.tasks.notifications.send_pending_email_notifications"
)
def send_pending_email_notifications() -> dict[str, int]:
    return run_async(_send_pending_email_notifications())


async def _send_pending_email_notifications() -> dict[str, int]:
    async with AsyncSessionLocal() as session:
        return await notification_service.send_pending_email_notifications(session)
