from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.config import get_settings
from marking_platform.errors import AppError
from marking_platform.models import (
    Device,
    Organization,
    OrganizationUser,
    RefreshToken,
    Subscription,
    User,
)
from marking_platform.permissions import scopes_for_role
from marking_platform.security import (
    create_access_token,
    hash_secret,
    new_token,
    sha256_text,
    utcnow,
    verify_secret,
)
from marking_platform.services.audit import audit_sink
from marking_platform.services.billing import (
    apply_plan_to_subscription,
    check_subscription_limit,
    get_billing_plan_by_code,
)
from marking_platform.services.notifications import queue_email_notification


def _as_aware(dt: datetime | None) -> datetime | None:
    if dt is None or dt.tzinfo is not None:
        return dt
    return dt.replace(tzinfo=timezone.utc)


async def _queue_email_verification(
    session: AsyncSession,
    *,
    organization: Organization,
    user: User,
) -> None:
    if not user.email:
        return
    raw_token = new_token()
    user.email_verification_token = sha256_text(raw_token)
    user.email_verification_sent_at = utcnow()
    verify_url = f"{get_settings().public_app_url}/verify-email?token={raw_token}"
    await queue_email_notification(
        session,
        organization_id=organization.id,
        user_id=user.id,
        recipient_email=user.email,
        kind="email_verification",
        subject="Подтверждение email Marking Platform",
        body_html=f'<a href="{verify_url}">Подтвердить email</a>',
    )


async def register_organization(
    session: AsyncSession,
    *,
    organization_type: str,
    organization_name: str,
    owner_login: str,
    password: str,
    owner_email: str | None = None,
    legal_name: str | None = None,
    country_code: str | None = None,
) -> tuple[Organization, User]:
    if organization_type not in {"plant", "supplier"}:
        raise AppError("validation_error", "Unsupported organization type")
    if await session.scalar(select(User).where(User.login == owner_login)):
        raise AppError("login_already_exists", "Login already exists", status.HTTP_409_CONFLICT)

    organization = Organization(
        type=organization_type,
        name=organization_name,
        legal_name=legal_name,
        country_code=country_code,
    )
    user = User(email=owner_email, login=owner_login, password_hash=hash_secret(password))
    session.add_all([organization, user])
    await session.flush()

    role = "plant_owner" if organization_type == "plant" else "supplier_admin"
    session.add(OrganizationUser(organization_id=organization.id, user_id=user.id, role=role))
    if organization_type == "plant":
        plan = await get_billing_plan_by_code(session, "starter_monthly")
        trial_ends_at = utcnow() + timedelta(days=plan.trial_days)
        subscription = Subscription(
            plant_id=organization.id,
            status="trial",
            trial_ends_at=trial_ends_at,
            expires_at=trial_ends_at,
        )
        apply_plan_to_subscription(subscription, plan)
        session.add(subscription)

    await audit_sink.record(
        session,
        organization_id=organization.id,
        actor_user_id=user.id,
        action="organization.registered",
        object_type="organization",
        object_id=organization.id,
        payload={"type": organization_type},
    )
    await _queue_email_verification(session, organization=organization, user=user)
    await session.commit()
    return organization, user


def create_refresh_token(
    session: AsyncSession, *, user_id: UUID, device_id: UUID | None = None
) -> str:
    settings = get_settings()
    raw = new_token()
    session.add(
        RefreshToken(
            user_id=user_id,
            device_id=device_id,
            token_hash=sha256_text(raw),
            expires_at=utcnow() + timedelta(days=settings.refresh_token_ttl_days),
        )
    )
    return raw


async def issue_tokens(
    session: AsyncSession, *, user: User, membership: OrganizationUser
) -> dict[str, object]:
    organization = await session.get(Organization, membership.organization_id)
    if organization is None:
        raise AppError(
            "organization_not_found", "Organization not found", status.HTTP_404_NOT_FOUND
        )
    scopes = scopes_for_role(membership.role)
    access = create_access_token(
        user_id=user.id,
        org_id=organization.id,
        org_type=organization.type,
        role=membership.role,
        scopes=scopes,
    )
    refresh = create_refresh_token(session, user_id=user.id)
    user.last_login_at = utcnow()
    await session.commit()
    return {
        "access_token": access,
        "refresh_token": refresh,
        "token_type": "bearer",
        "expires_in": get_settings().access_token_ttl_min * 60,
        "user": {"id": str(user.id), "email": user.email, "login": user.login},
        "context": {
            "org_id": str(organization.id),
            "org_type": organization.type,
            "role": membership.role,
            "scopes": scopes,
        },
    }


async def login(session: AsyncSession, *, login_name: str, password: str) -> dict[str, object]:
    settings = get_settings()
    user = await session.scalar(
        select(User).where(or_(User.login == login_name, User.email == login_name))
    )
    now = utcnow()
    locked_until = _as_aware(user.locked_until) if user else None
    if user and locked_until and locked_until > now:
        raise AppError(
            "account_locked",
            "Account is temporarily locked",
            status.HTTP_423_LOCKED,
            {"locked_until": locked_until.isoformat()},
        )
    if user is None or not user.is_active or not verify_secret(password, user.password_hash):
        if user:
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= settings.max_login_attempts:
                user.locked_until = now + timedelta(minutes=settings.account_lockout_minutes)
            await session.commit()
        raise AppError(
            "invalid_credentials", "Invalid login or password", status.HTTP_401_UNAUTHORIZED
        )
    user.failed_login_attempts = 0
    user.locked_until = None

    membership = await session.scalar(
        select(OrganizationUser)
        .where(OrganizationUser.user_id == user.id, OrganizationUser.status == "active")
        .order_by(OrganizationUser.created_at.asc())
    )
    if membership is None:
        raise AppError("membership_not_found", "User has no active organization")
    return await issue_tokens(session, user=user, membership=membership)


async def refresh(session: AsyncSession, *, refresh_token: str) -> dict[str, object]:
    stored = await session.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == sha256_text(refresh_token),
            RefreshToken.revoked_at.is_(None),
        )
    )
    stored_expires_at = _as_aware(stored.expires_at) if stored else None
    if stored is None or stored_expires_at is None or stored_expires_at < utcnow():
        raise AppError(
            "invalid_refresh_token", "Invalid refresh token", status.HTTP_401_UNAUTHORIZED
        )
    stored.revoked_at = utcnow()
    user = await session.get(User, stored.user_id)
    if user is None or not user.is_active:
        raise AppError(
            "invalid_refresh_token", "Invalid refresh token", status.HTTP_401_UNAUTHORIZED
        )
    membership = await session.scalar(
        select(OrganizationUser).where(
            OrganizationUser.user_id == user.id,
            OrganizationUser.status == "active",
        )
    )
    if membership is None:
        raise AppError("membership_not_found", "User has no active organization")
    return await issue_tokens(session, user=user, membership=membership)


async def create_user(
    session: AsyncSession,
    *,
    organization_id: UUID,
    login_name: str,
    password: str,
    role: str,
    email: str | None,
    actor_user_id: UUID,
) -> User:
    organization = await session.get(Organization, organization_id)
    if organization is None:
        raise AppError(
            "organization_not_found", "Organization not found", status.HTTP_404_NOT_FOUND
        )
    if organization.type == "plant":
        current_users = await session.scalar(
            select(func.count(OrganizationUser.id)).where(
                OrganizationUser.organization_id == organization_id,
                OrganizationUser.status == "active",
            )
        )
        await check_subscription_limit(
            session,
            plant_id=organization_id,
            limit_type="users",
            current_value=int(current_users or 0),
        )
    if await session.scalar(select(User).where(User.login == login_name)):
        raise AppError("login_already_exists", "Login already exists", status.HTTP_409_CONFLICT)
    user = User(login=login_name, email=email, password_hash=hash_secret(password))
    session.add(user)
    await session.flush()
    session.add(OrganizationUser(organization_id=organization_id, user_id=user.id, role=role))
    await audit_sink.record(
        session,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="user.created",
        object_type="user",
        object_id=user.id,
        payload={"role": role},
    )
    if user.email:
        await _queue_email_verification(session, organization=organization, user=user)
    await session.commit()
    return user


async def verify_email(session: AsyncSession, *, token: str) -> User:
    user = await session.scalar(
        select(User).where(User.email_verification_token == sha256_text(token))
    )
    if user is None:
        raise AppError("invalid_email_verification_token", "Invalid verification token", 400)
    user.email_verified = True
    user.email_verification_token = None
    user.email_verification_sent_at = None
    memberships = await session.scalars(
        select(OrganizationUser).where(
            OrganizationUser.user_id == user.id,
            OrganizationUser.status == "active",
        )
    )
    for membership in memberships:
        await audit_sink.record(
            session,
            organization_id=membership.organization_id,
            actor_user_id=user.id,
            action="user.email_verified",
            object_type="user",
            object_id=user.id,
        )
    await session.commit()
    return user


async def request_password_reset(session: AsyncSession, *, email: str) -> None:
    user = await session.scalar(select(User).where(User.email == email, User.is_active.is_(True)))
    if user is None:
        return
    raw_token = new_token()
    user.password_reset_token_hash = sha256_text(raw_token)
    user.password_reset_expires_at = utcnow() + timedelta(hours=1)
    membership = await session.scalar(
        select(OrganizationUser)
        .where(OrganizationUser.user_id == user.id, OrganizationUser.status == "active")
        .order_by(OrganizationUser.created_at.asc())
    )
    reset_url = f"{get_settings().public_app_url}/reset-password?token={raw_token}"
    await queue_email_notification(
        session,
        organization_id=membership.organization_id if membership else None,
        user_id=user.id,
        recipient_email=email,
        kind="password_reset",
        subject="Сброс пароля Marking Platform",
        body_html=f'<a href="{reset_url}">Сбросить пароль</a>',
    )
    await session.commit()


async def confirm_password_reset(session: AsyncSession, *, token: str, new_password: str) -> None:
    user = await session.scalar(
        select(User).where(User.password_reset_token_hash == sha256_text(token))
    )
    expires_at = _as_aware(user.password_reset_expires_at) if user else None
    if user is None or expires_at is None or expires_at < utcnow():
        raise AppError("invalid_password_reset_token", "Invalid password reset token", 400)
    user.password_hash = hash_secret(new_password)
    user.password_reset_token_hash = None
    user.password_reset_expires_at = None
    active_tokens = await session.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == user.id,
            RefreshToken.revoked_at.is_(None),
        )
    )
    for refresh_token in active_tokens:
        refresh_token.revoked_at = utcnow()
    memberships = await session.scalars(
        select(OrganizationUser).where(
            OrganizationUser.user_id == user.id,
            OrganizationUser.status == "active",
        )
    )
    for membership in memberships:
        await audit_sink.record(
            session,
            organization_id=membership.organization_id,
            actor_user_id=user.id,
            action="user.password_reset_confirmed",
            object_type="user",
            object_id=user.id,
        )
    await session.commit()


async def list_organization_users(
    session: AsyncSession,
    *,
    identity_org_id: UUID,
    limit: int = 20,
    offset: int = 0,
) -> list[tuple[User, OrganizationUser]]:
    result = await session.execute(
        select(User, OrganizationUser)
        .join(OrganizationUser, OrganizationUser.user_id == User.id)
        .where(OrganizationUser.organization_id == identity_org_id)
        .order_by(User.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return [(user, membership) for user, membership in result]


async def get_organization_user(
    session: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
) -> tuple[User, OrganizationUser]:
    row = (
        await session.execute(
            select(User, OrganizationUser)
            .join(OrganizationUser, OrganizationUser.user_id == User.id)
            .where(
                OrganizationUser.organization_id == organization_id,
                User.id == user_id,
            )
        )
    ).first()
    if row is None:
        raise AppError("user_not_found", "User not found", status.HTTP_404_NOT_FOUND)
    user, membership = row
    return user, membership


async def update_organization_user(
    session: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    actor_user_id: UUID,
    payload: object,
) -> User:
    user, membership = await get_organization_user(
        session,
        organization_id=organization_id,
        user_id=user_id,
    )
    values = payload.model_dump(exclude_unset=True)  # type: ignore[attr-defined]
    for field in ["email", "phone", "display_name", "is_active"]:
        if field in values:
            setattr(user, field, values[field])
    if "role" in values and values["role"]:
        membership.role = values["role"]
    if "status" in values and values["status"]:
        membership.status = values["status"]
    await audit_sink.record(
        session,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="user.updated",
        object_type="user",
        object_id=user.id,
        payload=values,
    )
    await session.commit()
    return user


async def deactivate_organization_user(
    session: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    actor_user_id: UUID,
) -> User:
    user, membership = await get_organization_user(
        session,
        organization_id=organization_id,
        user_id=user_id,
    )
    user.is_active = False
    user.deleted_at = utcnow()
    membership.status = "inactive"
    await audit_sink.record(
        session,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="user.deactivated",
        object_type="user",
        object_id=user.id,
    )
    await session.commit()
    return user


async def update_own_profile(
    session: AsyncSession,
    *,
    user_id: UUID,
    organization_id: UUID,
    payload: object,
) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise AppError("user_not_found", "User not found", status.HTTP_404_NOT_FOUND)
    for key, value in payload.model_dump(exclude_unset=True).items():  # type: ignore[attr-defined]
        setattr(user, key, value)
    await audit_sink.record(
        session,
        organization_id=organization_id,
        actor_user_id=user_id,
        action="user.profile_updated",
        object_type="user",
        object_id=user.id,
    )
    await session.commit()
    return user


async def change_own_password(
    session: AsyncSession,
    *,
    user_id: UUID,
    organization_id: UUID,
    current_password: str,
    new_password: str,
) -> None:
    user = await session.get(User, user_id)
    if user is None or not verify_secret(current_password, user.password_hash):
        raise AppError(
            "invalid_credentials", "Invalid current password", status.HTTP_401_UNAUTHORIZED
        )
    user.password_hash = hash_secret(new_password)
    active_tokens = await session.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
        )
    )
    for token in active_tokens:
        token.revoked_at = utcnow()
    await audit_sink.record(
        session,
        organization_id=organization_id,
        actor_user_id=user_id,
        action="user.password_changed",
        object_type="user",
        object_id=user.id,
    )
    await session.commit()


async def activate_device(
    session: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    name: str,
    device_uid: str,
) -> dict[str, object]:
    user = await session.get(User, user_id)
    if user is None:
        raise AppError("user_not_found", "User not found", status.HTTP_404_NOT_FOUND)
    membership = await session.scalar(
        select(OrganizationUser).where(
            OrganizationUser.user_id == user_id,
            OrganizationUser.organization_id == organization_id,
            OrganizationUser.status == "active",
        )
    )
    if membership is None:
        raise AppError("membership_not_found", "User has no active organization")
    device = Device(
        organization_id=organization_id,
        user_id=user_id,
        name=name,
        device_uid=device_uid,
        status="active",
        activated_at=utcnow(),
    )
    session.add(device)
    await session.flush()
    organization = await session.get(Organization, organization_id)
    if organization is None:
        raise AppError(
            "organization_not_found", "Organization not found", status.HTTP_404_NOT_FOUND
        )
    scopes = scopes_for_role(membership.role)
    access = create_access_token(
        user_id=user.id,
        org_id=organization_id,
        org_type=organization.type,
        role=membership.role,
        scopes=scopes,
        device_id=device.id,
    )
    refresh_raw = create_refresh_token(session, user_id=user.id, device_id=device.id)
    await audit_sink.record(
        session,
        organization_id=organization_id,
        actor_user_id=user.id,
        actor_device_id=device.id,
        action="device.activated",
        object_type="device",
        object_id=device.id,
    )
    await session.commit()
    return {
        "device_id": str(device.id),
        "access_token": access,
        "refresh_token": refresh_raw,
        "expires_in": get_settings().access_token_ttl_min * 60,
        "role": membership.role,
        "scopes": scopes,
    }
