from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Header, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.database import get_session
from marking_platform.errors import AppError
from marking_platform.models import Device, Organization, OrganizationUser, User
from marking_platform.security import decode_access_token, utcnow


@dataclass(frozen=True)
class Identity:
    user_id: UUID
    org_id: UUID
    org_type: str
    role: str
    scopes: list[str]
    device_id: UUID | None = None


def _bearer_token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("unauthorized", "Missing bearer token", status.HTTP_401_UNAUTHORIZED)
    return authorization.split(" ", 1)[1]


def get_current_identity(authorization: str | None = Header(default=None)) -> Identity:
    try:
        payload = decode_access_token(_bearer_token(authorization))
        device_id = payload.get("device_id")
        return Identity(
            user_id=UUID(payload["sub"]),
            org_id=UUID(payload["org_id"]),
            org_type=payload["org_type"],
            role=payload["role"],
            scopes=list(payload.get("scopes", [])),
            device_id=UUID(device_id) if device_id else None,
        )
    except AppError:
        raise
    except Exception as exc:
        raise AppError("unauthorized", "Invalid token", status.HTTP_401_UNAUTHORIZED) from exc


async def get_current_user(
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> tuple[Identity, User, Organization]:
    row = (
        await session.execute(
            select(User, Organization)
            .join(OrganizationUser, OrganizationUser.user_id == User.id)
            .join(Organization, Organization.id == OrganizationUser.organization_id)
            .where(
                User.id == identity.user_id,
                Organization.id == identity.org_id,
                OrganizationUser.status == "active",
                User.is_active.is_(True),
            )
        )
    ).first()
    if row is None:
        raise AppError("unauthorized", "User context is inactive", status.HTTP_401_UNAUTHORIZED)
    user, organization = row
    if identity.device_id:
        device = await session.get(Device, identity.device_id)
        if device is None or device.organization_id != identity.org_id or device.status != "active":
            raise AppError("unauthorized", "Device is inactive", status.HTTP_401_UNAUTHORIZED)
        device.last_seen_at = utcnow()
        await session.commit()
    return identity, user, organization
