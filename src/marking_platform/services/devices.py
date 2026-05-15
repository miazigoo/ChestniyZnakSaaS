from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity
from marking_platform.config import get_settings
from marking_platform.errors import AppError
from marking_platform.models import (
    Device,
    DeviceActivationCode,
    Organization,
    OrganizationUser,
    RefreshToken,
    User,
)
from marking_platform.permissions import ROLE_SCOPES, ensure_role, scopes_for_role
from marking_platform.schemas.devices import (
    DeviceActivateRequest,
    DeviceActivationCodeCreateRequest,
    DeviceUpdateRequest,
)
from marking_platform.security import create_access_token, new_token, sha256_text, utcnow
from marking_platform.services.audit import audit_sink
from marking_platform.services.auth import create_refresh_token


def _as_aware(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt
    return dt.replace(tzinfo=timezone.utc)


def _format_activation_code(raw: str) -> str:
    clean = "".join(ch for ch in raw.upper() if ch.isalnum())[:12]
    return "-".join([clean[0:4], clean[4:8], clean[8:12]])


async def _get_device_for_identity(
    session: AsyncSession, *, identity: Identity, device_id: UUID
) -> Device:
    device = await session.get(Device, device_id)
    if device is None or device.organization_id != identity.org_id:
        raise AppError("device_not_found", "Device not found", 404)
    return device


async def create_activation_code(
    session: AsyncSession,
    *,
    identity: Identity,
    payload: DeviceActivationCodeCreateRequest,
) -> dict[str, str]:
    ensure_role(identity.role, {"plant_owner", "plant_manager", "supplier_admin"})
    if payload.role not in ROLE_SCOPES:
        raise AppError("validation_error", "Unknown device role")
    membership = await session.scalar(
        select(OrganizationUser).where(
            OrganizationUser.organization_id == identity.org_id,
            OrganizationUser.user_id == payload.user_id,
            OrganizationUser.status == "active",
        )
    )
    if membership is None:
        raise AppError("user_not_found", "User not found", 404)
    membership.role = payload.role
    raw_code = _format_activation_code(new_token())
    activation = DeviceActivationCode(
        organization_id=identity.org_id,
        user_id=payload.user_id,
        code_hash=sha256_text(raw_code),
        device_name=payload.name,
        role=payload.role,
        expires_at=utcnow() + timedelta(hours=24),
    )
    session.add(activation)
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="device.activation_code_created",
        object_type="device_activation_code",
        object_id=activation.id,
        payload={"user_id": str(payload.user_id), "role": payload.role},
    )
    await session.commit()
    return {"activation_code": raw_code, "expires_at": activation.expires_at.isoformat()}


async def activate_device(
    session: AsyncSession, *, payload: DeviceActivateRequest
) -> dict[str, object]:
    activation = await session.scalar(
        select(DeviceActivationCode).where(
            DeviceActivationCode.code_hash == sha256_text(payload.activation_code),
            DeviceActivationCode.used.is_(False),
        )
    )
    if activation is None or _as_aware(activation.expires_at) <= utcnow():
        raise AppError("invalid_activation_code", "Activation code is invalid or expired", 401)
    user = await session.get(User, activation.user_id)
    organization = await session.get(Organization, activation.organization_id)
    if user is None or organization is None or not user.is_active:
        raise AppError("invalid_activation_code", "Activation code is invalid or expired", 401)
    membership = await session.scalar(
        select(OrganizationUser).where(
            OrganizationUser.organization_id == organization.id,
            OrganizationUser.user_id == user.id,
            OrganizationUser.status == "active",
        )
    )
    if membership is None:
        raise AppError("invalid_activation_code", "Activation code is invalid or expired", 401)
    membership.role = activation.role
    device = Device(
        organization_id=organization.id,
        user_id=user.id,
        name=activation.device_name,
        device_uid=payload.device_uid,
        status="active",
        activated_at=utcnow(),
        last_seen_at=utcnow(),
    )
    session.add(device)
    await session.flush()
    activation.used = True
    activation.used_at = utcnow()
    activation.device_id = device.id
    scopes = scopes_for_role(membership.role)
    access_token = create_access_token(
        user_id=user.id,
        org_id=organization.id,
        org_type=organization.type,
        role=membership.role,
        scopes=scopes,
        device_id=device.id,
    )
    refresh_token = create_refresh_token(session, user_id=user.id, device_id=device.id)
    await audit_sink.record(
        session,
        organization_id=organization.id,
        actor_user_id=user.id,
        actor_device_id=device.id,
        action="device.activated",
        object_type="device",
        object_id=device.id,
    )
    await session.commit()
    return {
        "device_id": str(device.id),
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_in": get_settings().access_token_ttl_min * 60,
        "role": membership.role,
        "scopes": scopes,
    }


async def list_devices(
    session: AsyncSession,
    *,
    identity: Identity,
    status_filter: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[Device]:
    ensure_role(identity.role, {"plant_owner", "plant_manager", "supplier_admin"})
    stmt = select(Device).where(Device.organization_id == identity.org_id)
    if status_filter:
        stmt = stmt.where(Device.status == status_filter)
    result = await session.scalars(
        stmt.order_by(Device.created_at.desc()).limit(limit).offset(offset)
    )
    return list(result)


async def get_device(session: AsyncSession, *, identity: Identity, device_id: UUID) -> Device:
    ensure_role(identity.role, {"plant_owner", "plant_manager", "supplier_admin"})
    return await _get_device_for_identity(session, identity=identity, device_id=device_id)


async def update_device(
    session: AsyncSession,
    *,
    identity: Identity,
    device_id: UUID,
    payload: DeviceUpdateRequest,
) -> Device:
    ensure_role(identity.role, {"plant_owner", "plant_manager", "supplier_admin"})
    device = await _get_device_for_identity(session, identity=identity, device_id=device_id)
    values = payload.model_dump(exclude_unset=True)
    for key, value in values.items():
        setattr(device, key, value)
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="device.updated",
        object_type="device",
        object_id=device.id,
        payload=values,
    )
    await session.commit()
    return device


async def revoke_device(session: AsyncSession, *, identity: Identity, device_id: UUID) -> Device:
    ensure_role(identity.role, {"plant_owner", "plant_manager", "supplier_admin"})
    device = await _get_device_for_identity(session, identity=identity, device_id=device_id)
    device.status = "revoked"
    active_tokens = await session.scalars(
        select(RefreshToken).where(
            RefreshToken.device_id == device.id,
            RefreshToken.revoked_at.is_(None),
        )
    )
    for token in active_tokens:
        token.revoked_at = utcnow()
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="device.revoked",
        object_type="device",
        object_id=device.id,
    )
    await session.commit()
    return device


async def delete_device(session: AsyncSession, *, identity: Identity, device_id: UUID) -> Device:
    device = await revoke_device(session, identity=identity, device_id=device_id)
    device.status = "deleted"
    await session.commit()
    return device
