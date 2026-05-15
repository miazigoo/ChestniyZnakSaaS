from marking_platform.database import AsyncSessionLocal
from marking_platform.services import cleanup as cleanup_service
from marking_platform.workers.celery_app import celery_app
from marking_platform.workers.tasks.utils import run_async


@celery_app.task(name="marking_platform.workers.tasks.cleanup.cleanup_expired_refresh_tokens")
def cleanup_expired_refresh_tokens() -> int:
    return run_async(_cleanup_expired_refresh_tokens())


async def _cleanup_expired_refresh_tokens() -> int:
    async with AsyncSessionLocal() as session:
        return await cleanup_service.cleanup_expired_refresh_tokens(session)


@celery_app.task(name="marking_platform.workers.tasks.cleanup.cleanup_expired_idempotency_keys")
def cleanup_expired_idempotency_keys() -> int:
    return run_async(_cleanup_expired_idempotency_keys())


async def _cleanup_expired_idempotency_keys() -> int:
    async with AsyncSessionLocal() as session:
        return await cleanup_service.cleanup_expired_idempotency_keys(session)


@celery_app.task(name="marking_platform.workers.tasks.cleanup.cleanup_expired_activation_codes")
def cleanup_expired_activation_codes() -> int:
    return run_async(_cleanup_expired_activation_codes())


async def _cleanup_expired_activation_codes() -> int:
    async with AsyncSessionLocal() as session:
        return await cleanup_service.cleanup_expired_activation_codes(session)
