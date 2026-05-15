from datetime import timedelta
from uuid import UUID

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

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


def register_organization(
    session: Session,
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
    if session.scalar(select(User).where(User.login == owner_login)):
        raise AppError("login_already_exists", "Login already exists", status.HTTP_409_CONFLICT)

    organization = Organization(
        type=organization_type,
        name=organization_name,
        legal_name=legal_name,
        country_code=country_code,
    )
    user = User(email=owner_email, login=owner_login, password_hash=hash_secret(password))
    session.add_all([organization, user])
    session.flush()

    role = "plant_owner" if organization_type == "plant" else "supplier_admin"
    session.add(OrganizationUser(organization_id=organization.id, user_id=user.id, role=role))
    if organization_type == "plant":
        session.add(Subscription(plant_id=organization.id))

    audit_sink.record(
        session,
        organization_id=organization.id,
        actor_user_id=user.id,
        action="organization.registered",
        object_type="organization",
        object_id=organization.id,
        payload={"type": organization_type},
    )
    session.commit()
    return organization, user


def create_refresh_token(session: Session, *, user_id: UUID, device_id: UUID | None = None) -> str:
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


def issue_tokens(
    session: Session, *, user: User, membership: OrganizationUser
) -> dict[str, object]:
    organization = session.get(Organization, membership.organization_id)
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
    session.commit()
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


def login(session: Session, *, login_name: str, password: str) -> dict[str, object]:
    user = session.scalar(select(User).where(User.login == login_name))
    if user is None or not user.is_active or not verify_secret(password, user.password_hash):
        raise AppError(
            "invalid_credentials", "Invalid login or password", status.HTTP_401_UNAUTHORIZED
        )

    membership = session.scalar(
        select(OrganizationUser)
        .where(OrganizationUser.user_id == user.id, OrganizationUser.status == "active")
        .order_by(OrganizationUser.created_at.asc())
    )
    if membership is None:
        raise AppError("membership_not_found", "User has no active organization")
    return issue_tokens(session, user=user, membership=membership)


def refresh(session: Session, *, refresh_token: str) -> dict[str, object]:
    stored = session.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == sha256_text(refresh_token),
            RefreshToken.revoked_at.is_(None),
        )
    )
    if stored is None or stored.expires_at < utcnow():
        raise AppError(
            "invalid_refresh_token", "Invalid refresh token", status.HTTP_401_UNAUTHORIZED
        )
    stored.revoked_at = utcnow()
    user = session.get(User, stored.user_id)
    if user is None or not user.is_active:
        raise AppError(
            "invalid_refresh_token", "Invalid refresh token", status.HTTP_401_UNAUTHORIZED
        )
    membership = session.scalar(
        select(OrganizationUser).where(
            OrganizationUser.user_id == user.id,
            OrganizationUser.status == "active",
        )
    )
    if membership is None:
        raise AppError("membership_not_found", "User has no active organization")
    return issue_tokens(session, user=user, membership=membership)


def create_user(
    session: Session,
    *,
    organization_id: UUID,
    login_name: str,
    password: str,
    role: str,
    email: str | None,
    actor_user_id: UUID,
) -> User:
    if session.scalar(select(User).where(User.login == login_name)):
        raise AppError("login_already_exists", "Login already exists", status.HTTP_409_CONFLICT)
    user = User(login=login_name, email=email, password_hash=hash_secret(password))
    session.add(user)
    session.flush()
    session.add(OrganizationUser(organization_id=organization_id, user_id=user.id, role=role))
    audit_sink.record(
        session,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="user.created",
        object_type="user",
        object_id=user.id,
        payload={"role": role},
    )
    session.commit()
    return user


def activate_device(
    session: Session,
    *,
    organization_id: UUID,
    user_id: UUID,
    name: str,
    device_uid: str,
) -> dict[str, object]:
    user = session.get(User, user_id)
    if user is None:
        raise AppError("user_not_found", "User not found", status.HTTP_404_NOT_FOUND)
    membership = session.scalar(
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
    session.flush()
    organization = session.get(Organization, organization_id)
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
    audit_sink.record(
        session,
        organization_id=organization_id,
        actor_user_id=user.id,
        actor_device_id=device.id,
        action="device.activated",
        object_type="device",
        object_id=device.id,
    )
    session.commit()
    return {
        "device_id": str(device.id),
        "access_token": access,
        "refresh_token": refresh_raw,
        "expires_in": get_settings().access_token_ttl_min * 60,
        "role": membership.role,
        "scopes": scopes,
    }
