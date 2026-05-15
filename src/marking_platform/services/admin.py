from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from uuid import UUID

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity
from marking_platform.errors import AppError
from marking_platform.models import (
    AuditLog,
    BillingPayment,
    Organization,
    PackageItem,
    ProductionOrder,
    Subscription,
)
from marking_platform.security import utcnow
from marking_platform.services.audit import audit_sink


def ensure_platform_admin(identity: Identity) -> None:
    if identity.role != "platform_super_admin":
        raise AppError("forbidden", "Platform super admin role required", status.HTTP_403_FORBIDDEN)


def _as_aware(dt: datetime | None) -> datetime | None:
    if dt is None or dt.tzinfo is not None:
        return dt
    return dt.replace(tzinfo=timezone.utc)


async def list_organizations(
    session: AsyncSession,
    *,
    identity: Identity,
    organization_type: str | None = None,
    organization_status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[Organization]:
    ensure_platform_admin(identity)
    stmt = select(Organization)
    if organization_type:
        stmt = stmt.where(Organization.type == organization_type)
    if organization_status:
        stmt = stmt.where(Organization.status == organization_status)
    else:
        stmt = stmt.where(Organization.deleted_at.is_(None))
    result = await session.scalars(
        stmt.order_by(Organization.created_at.desc()).limit(limit).offset(offset)
    )
    return list(result)


async def get_organization(
    session: AsyncSession, *, identity: Identity, organization_id: UUID
) -> Organization:
    ensure_platform_admin(identity)
    organization = await session.get(Organization, organization_id)
    if organization is None:
        raise AppError(
            "organization_not_found", "Organization not found", status.HTTP_404_NOT_FOUND
        )
    return organization


async def suspend_organization(
    session: AsyncSession, *, identity: Identity, organization_id: UUID
) -> Organization:
    organization = await get_organization(
        session, identity=identity, organization_id=organization_id
    )
    organization.status = "suspended"
    await audit_sink.record(
        session,
        organization_id=organization.id,
        actor_user_id=identity.user_id,
        action="admin.organization_suspended",
        object_type="organization",
        object_id=organization.id,
    )
    await session.commit()
    return organization


async def activate_organization(
    session: AsyncSession, *, identity: Identity, organization_id: UUID
) -> Organization:
    organization = await get_organization(
        session, identity=identity, organization_id=organization_id
    )
    organization.status = "active"
    organization.deleted_at = None
    await audit_sink.record(
        session,
        organization_id=organization.id,
        actor_user_id=identity.user_id,
        action="admin.organization_activated",
        object_type="organization",
        object_id=organization.id,
    )
    await session.commit()
    return organization


async def delete_organization(
    session: AsyncSession, *, identity: Identity, organization_id: UUID
) -> Organization:
    organization = await get_organization(
        session, identity=identity, organization_id=organization_id
    )
    organization.status = "deleted"
    organization.deleted_at = utcnow()
    await audit_sink.record(
        session,
        organization_id=organization.id,
        actor_user_id=identity.user_id,
        action="admin.organization_deleted",
        object_type="organization",
        object_id=organization.id,
    )
    await session.commit()
    return organization


async def list_subscriptions(
    session: AsyncSession,
    *,
    identity: Identity,
    subscription_status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[Subscription]:
    ensure_platform_admin(identity)
    stmt = select(Subscription)
    if subscription_status:
        stmt = stmt.where(Subscription.status == subscription_status)
    result = await session.scalars(
        stmt.order_by(Subscription.created_at.desc()).limit(limit).offset(offset)
    )
    return list(result)


async def get_subscription(
    session: AsyncSession, *, identity: Identity, subscription_id: UUID
) -> Subscription:
    ensure_platform_admin(identity)
    subscription = await session.get(Subscription, subscription_id)
    if subscription is None:
        raise AppError(
            "subscription_not_found", "Subscription not found", status.HTTP_404_NOT_FOUND
        )
    return subscription


async def extend_subscription(
    session: AsyncSession,
    *,
    identity: Identity,
    subscription_id: UUID,
    days: int,
    reason: str | None,
) -> Subscription:
    subscription = await get_subscription(
        session, identity=identity, subscription_id=subscription_id
    )
    now = utcnow()
    current_expires_at = _as_aware(subscription.expires_at)
    base = current_expires_at if current_expires_at and current_expires_at > now else now
    subscription.status = "active"
    subscription.expires_at = base + timedelta(days=days)
    subscription.grace_period_ends_at = None
    await audit_sink.record(
        session,
        organization_id=subscription.plant_id,
        actor_user_id=identity.user_id,
        action="admin.subscription_extended",
        object_type="subscription",
        object_id=subscription.id,
        payload={"days": days, "reason": reason},
    )
    await session.commit()
    return subscription


async def activate_subscription(
    session: AsyncSession,
    *,
    identity: Identity,
    subscription_id: UUID,
    days: int,
    reason: str | None,
) -> Subscription:
    subscription = await get_subscription(
        session, identity=identity, subscription_id=subscription_id
    )
    now = utcnow()
    subscription.status = "active"
    subscription.started_at = now
    subscription.expires_at = now + timedelta(days=days)
    subscription.grace_period_ends_at = None
    await audit_sink.record(
        session,
        organization_id=subscription.plant_id,
        actor_user_id=identity.user_id,
        action="admin.subscription_activated",
        object_type="subscription",
        object_id=subscription.id,
        payload={"days": days, "reason": reason},
    )
    await session.commit()
    return subscription


async def list_payments(
    session: AsyncSession,
    *,
    identity: Identity,
    payment_status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[BillingPayment]:
    ensure_platform_admin(identity)
    stmt = select(BillingPayment)
    if payment_status:
        stmt = stmt.where(BillingPayment.status == payment_status)
    result = await session.scalars(
        stmt.order_by(BillingPayment.created_at.desc()).limit(limit).offset(offset)
    )
    return list(result)


async def get_payment(
    session: AsyncSession, *, identity: Identity, payment_id: UUID
) -> BillingPayment:
    ensure_platform_admin(identity)
    payment = await session.get(BillingPayment, payment_id)
    if payment is None:
        raise AppError("payment_not_found", "Payment not found", status.HTTP_404_NOT_FOUND)
    return payment


async def get_stats(session: AsyncSession, *, identity: Identity) -> dict[str, int | str]:
    ensure_platform_admin(identity)
    now = utcnow()
    today_start = datetime.combine(now.date(), time.min, tzinfo=timezone.utc)
    today_end = today_start + timedelta(days=1)

    plants_total = await session.scalar(
        select(func.count(Organization.id)).where(Organization.type == "plant")
    )
    suppliers_total = await session.scalar(
        select(func.count(Organization.id)).where(Organization.type == "supplier")
    )
    active_subscriptions = await session.scalar(
        select(func.count(Subscription.id)).where(Subscription.status == "active")
    )
    trial_subscriptions = await session.scalar(
        select(func.count(Subscription.id)).where(Subscription.status == "trial")
    )
    orders_today = await session.scalar(
        select(func.count(ProductionOrder.id)).where(
            ProductionOrder.created_at >= today_start,
            ProductionOrder.created_at < today_end,
        )
    )
    codes_packed_today = await session.scalar(
        select(func.count(PackageItem.id)).where(
            PackageItem.created_at >= today_start,
            PackageItem.created_at < today_end,
        )
    )
    active_amounts = await session.scalars(
        select(Subscription.amount_value).where(Subscription.status == "active")
    )
    mrr = Decimal("0")
    for amount in active_amounts:
        try:
            mrr += Decimal(str(amount))
        except InvalidOperation:
            continue

    return {
        "plants_total": int(plants_total or 0),
        "suppliers_total": int(suppliers_total or 0),
        "active_subscriptions": int(active_subscriptions or 0),
        "trial_subscriptions": int(trial_subscriptions or 0),
        "mrr": str(mrr),
        "orders_today": int(orders_today or 0),
        "codes_packed_today": int(codes_packed_today or 0),
    }


async def list_audit_logs(
    session: AsyncSession,
    *,
    identity: Identity,
    organization_id: UUID | None = None,
    action: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[AuditLog]:
    ensure_platform_admin(identity)
    stmt = select(AuditLog)
    if organization_id:
        stmt = stmt.where(AuditLog.organization_id == organization_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    result = await session.scalars(
        stmt.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
    )
    return list(result)
