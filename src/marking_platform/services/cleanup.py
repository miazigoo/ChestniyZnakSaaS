from sqlalchemy import delete
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.models import DeviceActivationCode, IdempotencyKey, RefreshToken
from marking_platform.security import utcnow


async def cleanup_expired_refresh_tokens(session: AsyncSession) -> int:
    result = await session.execute(delete(RefreshToken).where(RefreshToken.expires_at <= utcnow()))
    await session.commit()
    return int(result.rowcount or 0) if isinstance(result, CursorResult) else 0


async def cleanup_expired_idempotency_keys(session: AsyncSession) -> int:
    result = await session.execute(
        delete(IdempotencyKey).where(IdempotencyKey.expires_at <= utcnow())
    )
    await session.commit()
    return int(result.rowcount or 0) if isinstance(result, CursorResult) else 0


async def cleanup_expired_activation_codes(session: AsyncSession) -> int:
    result = await session.execute(
        delete(DeviceActivationCode).where(
            DeviceActivationCode.used.is_(False),
            DeviceActivationCode.expires_at <= utcnow(),
        )
    )
    await session.commit()
    return int(result.rowcount or 0) if isinstance(result, CursorResult) else 0
