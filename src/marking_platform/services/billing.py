from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity
from marking_platform.config import Settings, get_settings
from marking_platform.errors import AppError
from marking_platform.models import (
    BillingPayment,
    BillingPlan,
    EmailNotification,
    Organization,
    OrganizationUser,
    Subscription,
    User,
)
from marking_platform.permissions import ensure_role
from marking_platform.schemas.billing import (
    BillingCheckoutRequest,
    BillingPlanResponse,
    YooKassaWebhookRequest,
)
from marking_platform.security import new_token, utcnow
from marking_platform.services.audit import audit_sink
from marking_platform.services.notifications import queue_email_notification
from marking_platform.services.yookassa import (
    YooKassaGateway,
    parse_payment_response,
    yookassa_gateway,
)

DEFAULT_BILLING_PLANS: tuple[dict[str, object], ...] = (
    {
        "code": "starter_monthly",
        "name": "Стартер",
        "description": "Базовый тариф для запуска маркировки с одним заводом",
        "amount_value": "8000.00",
        "currency": "RUB",
        "period_days": 30,
        "trial_days": 14,
        "max_orders_per_month": 50,
        "max_codes_per_order": 10000,
        "max_users": 5,
        "max_suppliers": 10,
        "features_json": {"features": ["orders", "codes", "packaging", "exports"]},
        "sort_order": 10,
    },
    {
        "code": "professional_monthly",
        "name": "Профессионал",
        "description": "Расширенный тариф для растущего производства",
        "amount_value": "15000.00",
        "currency": "RUB",
        "period_days": 30,
        "trial_days": 14,
        "max_orders_per_month": 200,
        "max_codes_per_order": 50000,
        "max_users": 15,
        "max_suppliers": 30,
        "features_json": {"features": ["orders", "codes", "packaging", "exports", "audit"]},
        "sort_order": 20,
    },
    {
        "code": "enterprise_monthly",
        "name": "Энтерпрайз",
        "description": "Максимальный тариф без встроенных лимитов",
        "amount_value": "35000.00",
        "currency": "RUB",
        "period_days": 30,
        "trial_days": 14,
        "max_orders_per_month": None,
        "max_codes_per_order": None,
        "max_users": None,
        "max_suppliers": None,
        "features_json": {
            "features": ["orders", "codes", "packaging", "exports", "audit", "priority_support"]
        },
        "sort_order": 30,
    },
)


def billing_plan_to_response(plan: BillingPlan) -> BillingPlanResponse:
    features_json = plan.features_json or {}
    features = features_json.get("features", [])
    return BillingPlanResponse(
        code=plan.code,
        name=plan.name,
        amount_value=plan.amount_value,
        currency=plan.currency,
        period_days=plan.period_days,
        description=plan.description or "",
        trial_days=plan.trial_days,
        limits={
            "max_orders_per_month": plan.max_orders_per_month,
            "max_codes_per_order": plan.max_codes_per_order,
            "max_users": plan.max_users,
            "max_suppliers": plan.max_suppliers,
        },
        features=features if isinstance(features, list) else [],
    )


def monthly_plan(settings: Settings | None = None) -> BillingPlanResponse:
    cfg = settings or get_settings()
    return BillingPlanResponse(
        code="starter_monthly",
        name="Стартер",
        amount_value=f"{cfg.subscription_monthly_price_rub:.2f}",
        currency="RUB",
        period_days=cfg.subscription_period_days,
        description="Подписка на платформу маркировки на месяц",
        trial_days=cfg.subscription_trial_days,
        limits={
            "max_orders_per_month": 50,
            "max_codes_per_order": 10000,
            "max_users": 5,
            "max_suppliers": 10,
        },
        features=["orders", "codes", "packaging", "exports"],
    )


def _as_aware(dt: datetime | None) -> datetime | None:
    if dt is None or dt.tzinfo is not None:
        return dt
    return dt.replace(tzinfo=timezone.utc)


async def get_or_create_subscription(session: AsyncSession, *, plant_id: UUID) -> Subscription:
    subscription = await session.scalar(
        select(Subscription).where(Subscription.plant_id == plant_id)
    )
    if subscription:
        return subscription
    plan = await get_billing_plan_by_code(session, "starter_monthly")
    trial_ends_at = utcnow() + timedelta(days=plan.trial_days)
    subscription = Subscription(
        plant_id=plant_id,
        plan_code=plan.code,
        status="trial",
        amount_value=plan.amount_value,
        currency=plan.currency,
        period_days=plan.period_days,
        trial_ends_at=trial_ends_at,
        expires_at=trial_ends_at,
        max_orders_per_month=plan.max_orders_per_month,
        max_codes_per_order=plan.max_codes_per_order,
        max_users=plan.max_users,
        max_suppliers=plan.max_suppliers,
        features_json=plan.features_json,
    )
    session.add(subscription)
    await session.flush()
    return subscription


async def ensure_default_billing_plans(session: AsyncSession) -> None:
    existing_count = await session.scalar(select(func.count(BillingPlan.id)))
    if existing_count:
        return
    for plan_data in DEFAULT_BILLING_PLANS:
        session.add(BillingPlan(**plan_data))
    await session.flush()


async def list_billing_plans(session: AsyncSession) -> list[BillingPlan]:
    await ensure_default_billing_plans(session)
    result = await session.scalars(
        select(BillingPlan)
        .where(BillingPlan.is_active.is_(True))
        .order_by(BillingPlan.sort_order.asc(), BillingPlan.amount_value.asc())
    )
    return list(result)


async def get_billing_plan_by_code(session: AsyncSession, code: str) -> BillingPlan:
    await ensure_default_billing_plans(session)
    plan = await session.scalar(
        select(BillingPlan).where(BillingPlan.code == code, BillingPlan.is_active.is_(True))
    )
    if plan is None:
        raise AppError("unknown_billing_plan", "Unknown billing plan", status.HTTP_404_NOT_FOUND)
    return plan


def apply_plan_to_subscription(subscription: Subscription, plan: BillingPlan) -> None:
    subscription.plan_code = plan.code
    subscription.amount_value = plan.amount_value
    subscription.currency = plan.currency
    subscription.period_days = plan.period_days
    subscription.max_orders_per_month = plan.max_orders_per_month
    subscription.max_codes_per_order = plan.max_codes_per_order
    subscription.max_users = plan.max_users
    subscription.max_suppliers = plan.max_suppliers
    subscription.features_json = plan.features_json
    subscription.limits_json = {
        "max_orders_per_month": plan.max_orders_per_month,
        "max_codes_per_order": plan.max_codes_per_order,
        "max_users": plan.max_users,
        "max_suppliers": plan.max_suppliers,
    }


async def get_current_subscription(session: AsyncSession, *, identity: Identity) -> Subscription:
    if identity.org_type != "plant":
        raise AppError(
            "forbidden", "Only plant organizations have subscriptions", status.HTTP_403_FORBIDDEN
        )
    return await get_or_create_subscription(session, plant_id=identity.org_id)


async def ensure_subscription_active(session: AsyncSession, *, plant_id: UUID) -> Subscription:
    subscription = await get_or_create_subscription(session, plant_id=plant_id)
    now = utcnow()
    expires_at = _as_aware(subscription.expires_at)
    grace_period_ends_at = _as_aware(subscription.grace_period_ends_at)
    if subscription.status in {"trial", "active"} and expires_at and expires_at > now:
        return subscription
    if (
        subscription.status == "grace_period"
        and grace_period_ends_at
        and grace_period_ends_at > now
    ):
        return subscription
    raise AppError(
        "subscription_inactive",
        "Active subscription is required",
        status.HTTP_402_PAYMENT_REQUIRED,
        {"expires_at": expires_at.isoformat() if expires_at else None},
    )


async def create_checkout_payment(
    session: AsyncSession,
    *,
    identity: Identity,
    payload: BillingCheckoutRequest,
    gateway: YooKassaGateway | None = None,
    settings: Settings | None = None,
) -> tuple[Subscription, BillingPayment]:
    ensure_role(identity.role, {"plant_owner"})
    if identity.org_type != "plant":
        raise AppError(
            "forbidden", "Only plant can pay for subscription", status.HTTP_403_FORBIDDEN
        )
    cfg = settings or get_settings()
    provider = gateway or yookassa_gateway
    plan = await get_billing_plan_by_code(session, payload.plan_code)

    subscription = await get_or_create_subscription(session, plant_id=identity.org_id)
    apply_plan_to_subscription(subscription, plan)
    subscription.status = "pending_payment"
    await session.flush()

    idempotence_key = f"sub-initial-{subscription.id}-{new_token()}"
    return_url = payload.return_url or f"{cfg.public_app_url}/billing/return"
    provider_response = await provider.create_initial_subscription_payment(
        amount_value=plan.amount_value,
        currency=plan.currency,
        return_url=return_url,
        description="Подписка Marking Platform на 1 месяц",
        metadata={
            "plant_id": str(identity.org_id),
            "subscription_id": str(subscription.id),
            "plan_code": plan.code,
            "payment_kind": "initial",
        },
        idempotence_key=idempotence_key,
    )
    payment = BillingPayment(
        subscription_id=subscription.id,
        plant_id=identity.org_id,
        provider_payment_id=provider_response.provider_payment_id,
        idempotence_key=idempotence_key,
        kind="initial",
        status=provider_response.status,
        amount_value=provider_response.amount_value,
        currency=provider_response.currency,
        confirmation_url=provider_response.confirmation_url,
        payment_method_id=provider_response.payment_method_id,
        paid=provider_response.paid,
        refundable=provider_response.refundable,
        test=provider_response.test,
        raw_payload_json=provider_response.raw,
    )
    session.add(payment)
    await session.flush()
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="billing.checkout_created",
        object_type="billing_payment",
        object_id=payment.id,
        payload={"provider_payment_id": provider_response.provider_payment_id},
    )
    await session.commit()
    return subscription, payment


async def create_recurring_charge(
    session: AsyncSession,
    *,
    plant_id: UUID,
    gateway: YooKassaGateway | None = None,
) -> BillingPayment:
    provider = gateway or yookassa_gateway
    subscription = await get_or_create_subscription(session, plant_id=plant_id)
    if not subscription.auto_renew or not subscription.yookassa_payment_method_id:
        raise AppError("subscription_autopay_disabled", "Subscription autopay is disabled")
    if subscription.status not in {"active", "past_due"}:
        raise AppError("subscription_inactive", "Subscription is not renewable")

    idempotence_key = f"sub-renew-{subscription.id}-{new_token()}"
    response = await provider.create_recurring_payment(
        amount_value=subscription.amount_value,
        currency=subscription.currency,
        payment_method_id=subscription.yookassa_payment_method_id,
        description="Продление подписки Marking Platform на 1 месяц",
        metadata={
            "plant_id": str(plant_id),
            "subscription_id": str(subscription.id),
            "plan_code": subscription.plan_code,
            "payment_kind": "recurring",
        },
        idempotence_key=idempotence_key,
    )
    payment = BillingPayment(
        subscription_id=subscription.id,
        plant_id=plant_id,
        provider_payment_id=response.provider_payment_id,
        idempotence_key=idempotence_key,
        kind="recurring",
        status=response.status,
        amount_value=response.amount_value,
        currency=response.currency,
        payment_method_id=response.payment_method_id,
        paid=response.paid,
        refundable=response.refundable,
        test=response.test,
        raw_payload_json=response.raw,
    )
    session.add(payment)
    if response.paid:
        activate_subscription_from_payment(
            subscription,
            payment,
            payment_method_saved=response.payment_method_saved,
        )
    await session.commit()
    return payment


async def _plant_owner_emails(session: AsyncSession, *, plant_id: UUID) -> list[str]:
    result = await session.scalars(
        select(User.email)
        .join(OrganizationUser, OrganizationUser.user_id == User.id)
        .where(
            OrganizationUser.organization_id == plant_id,
            OrganizationUser.role == "plant_owner",
            OrganizationUser.status == "active",
            User.is_active.is_(True),
            User.email.is_not(None),
        )
    )
    return [email for email in result if email]


async def _notification_already_queued(session: AsyncSession, *, plant_id: UUID, kind: str) -> bool:
    existing = await session.scalar(
        select(EmailNotification.id).where(
            EmailNotification.organization_id == plant_id,
            EmailNotification.kind == kind,
        )
    )
    return existing is not None


async def _queue_subscription_email_once(
    session: AsyncSession,
    *,
    plant_id: UUID,
    kind: str,
    subject: str,
    body_html: str,
) -> int:
    if await _notification_already_queued(session, plant_id=plant_id, kind=kind):
        return 0
    queued = 0
    for email in await _plant_owner_emails(session, plant_id=plant_id):
        await queue_email_notification(
            session,
            organization_id=plant_id,
            recipient_email=email,
            kind=kind,
            subject=subject,
            body_html=body_html,
        )
        queued += 1
    return queued


async def process_expired_subscriptions(
    session: AsyncSession,
    *,
    gateway: YooKassaGateway | None = None,
    settings: Settings | None = None,
) -> dict[str, int]:
    cfg = settings or get_settings()
    now = utcnow()
    result = {
        "moved_to_grace": 0,
        "suspended": 0,
        "auto_renew_started": 0,
        "notifications_queued": 0,
    }

    expired = list(
        await session.scalars(
            select(Subscription).where(
                Subscription.status.in_(["trial", "active"]),
                Subscription.expires_at.is_not(None),
                Subscription.expires_at <= now,
            )
        )
    )
    for subscription in expired:
        if (
            subscription.status == "active"
            and subscription.auto_renew
            and subscription.yookassa_payment_method_id
        ):
            try:
                await create_recurring_charge(
                    session,
                    plant_id=subscription.plant_id,
                    gateway=gateway,
                )
            except AppError:
                subscription.status = "grace_period"
                subscription.grace_period_ends_at = now + timedelta(
                    days=cfg.subscription_grace_period_days
                )
                result["moved_to_grace"] += 1
            else:
                result["auto_renew_started"] += 1
                continue
        else:
            subscription.status = "grace_period"
            subscription.grace_period_ends_at = now + timedelta(
                days=cfg.subscription_grace_period_days
            )
            result["moved_to_grace"] += 1

        result["notifications_queued"] += await _queue_subscription_email_once(
            session,
            plant_id=subscription.plant_id,
            kind=f"subscription_expired:{subscription.id}",
            subject="Подписка истекла. 3 дня для оплаты",
            body_html="<p>Подписка Marking Platform истекла. Доступ сохранён на grace period.</p>",
        )

    grace_expired = list(
        await session.scalars(
            select(Subscription).where(
                Subscription.status == "grace_period",
                Subscription.grace_period_ends_at.is_not(None),
                Subscription.grace_period_ends_at <= now,
            )
        )
    )
    for subscription in grace_expired:
        subscription.status = "suspended"
        result["suspended"] += 1
        result["notifications_queued"] += await _queue_subscription_email_once(
            session,
            plant_id=subscription.plant_id,
            kind=f"subscription_suspended:{subscription.id}",
            subject="Доступ к Marking Platform приостановлен",
            body_html="<p>Подписка не оплачена после grace period. Доступ приостановлен.</p>",
        )

    await session.commit()
    return result


async def send_expiry_warnings(
    session: AsyncSession,
    *,
    warning_days: tuple[int, ...] = (7, 1),
) -> dict[str, int]:
    now = utcnow()
    queued = 0
    for days in warning_days:
        window_start = now + timedelta(days=days)
        window_end = window_start + timedelta(days=1)
        subscriptions = list(
            await session.scalars(
                select(Subscription).where(
                    Subscription.status.in_(["trial", "active"]),
                    Subscription.expires_at.is_not(None),
                    Subscription.expires_at >= window_start,
                    Subscription.expires_at < window_end,
                )
            )
        )
        for subscription in subscriptions:
            queued += await _queue_subscription_email_once(
                session,
                plant_id=subscription.plant_id,
                kind=f"subscription_expiry_warning_{days}d:{subscription.id}",
                subject=f"Подписка истекает через {days} дн.",
                body_html=f"<p>Подписка Marking Platform истекает через {days} дн.</p>",
            )
    await session.commit()
    return {"notifications_queued": queued}


async def renew_subscription_for_identity(
    session: AsyncSession,
    *,
    identity: Identity,
    plant_id: UUID,
    gateway: YooKassaGateway | None = None,
) -> BillingPayment:
    if identity.role != "platform_super_admin" and identity.org_id != plant_id:
        raise AppError("forbidden", "Access denied", status.HTTP_403_FORBIDDEN)
    return await create_recurring_charge(session, plant_id=plant_id, gateway=gateway)


async def change_subscription_plan(
    session: AsyncSession,
    *,
    identity: Identity,
    plan_code: str,
) -> Subscription:
    ensure_role(identity.role, {"plant_owner"})
    if identity.org_type != "plant":
        raise AppError("forbidden", "Only plant can change plan", status.HTTP_403_FORBIDDEN)
    plan = await get_billing_plan_by_code(session, plan_code)
    subscription = await get_or_create_subscription(session, plant_id=identity.org_id)
    apply_plan_to_subscription(subscription, plan)
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="billing.plan_changed",
        object_type="subscription",
        object_id=subscription.id,
        payload={"plan_code": plan.code},
    )
    await session.commit()
    return subscription


async def check_subscription_limit(
    session: AsyncSession,
    *,
    plant_id: UUID,
    limit_type: str,
    current_value: int,
) -> None:
    subscription = await ensure_subscription_active(session, plant_id=plant_id)
    limit_map = {
        "orders_per_month": subscription.max_orders_per_month,
        "codes_per_order": subscription.max_codes_per_order,
        "users": subscription.max_users,
        "suppliers": subscription.max_suppliers,
    }
    limit = limit_map.get(limit_type)
    if limit is not None and current_value >= limit:
        raise AppError(
            "subscription_limit_reached",
            f"Subscription limit reached for {limit_type}. Upgrade your plan.",
            status.HTTP_402_PAYMENT_REQUIRED,
            {"limit": limit, "current": current_value, "limit_type": limit_type},
        )


async def list_payments(
    session: AsyncSession,
    *,
    identity: Identity,
    limit: int = 20,
    offset: int = 0,
) -> list[BillingPayment]:
    if identity.role == "platform_super_admin":
        stmt = select(BillingPayment)
    elif identity.org_type == "plant":
        stmt = select(BillingPayment).where(BillingPayment.plant_id == identity.org_id)
    else:
        raise AppError("forbidden", "Access denied", status.HTTP_403_FORBIDDEN)
    result = await session.scalars(
        stmt.order_by(BillingPayment.created_at.desc()).limit(limit).offset(offset)
    )
    return list(result)


async def get_payment(
    session: AsyncSession, *, identity: Identity, payment_id: UUID
) -> BillingPayment:
    payment = await session.get(BillingPayment, payment_id)
    if payment is None:
        raise AppError("billing_payment_not_found", "Billing payment not found", 404)
    if identity.role != "platform_super_admin" and payment.plant_id != identity.org_id:
        raise AppError("forbidden", "Access denied", status.HTTP_403_FORBIDDEN)
    return payment


async def apply_yookassa_webhook(
    session: AsyncSession,
    *,
    payload: YooKassaWebhookRequest,
    gateway: YooKassaGateway | None = None,
    settings: Settings | None = None,
) -> BillingPayment:
    cfg = settings or get_settings()
    provider = gateway or yookassa_gateway
    payment_payload = payload.object
    provider_payment_id = str(payment_payload["id"])
    provider_response = (
        await provider.get_payment(provider_payment_id)
        if cfg.yookassa_verify_webhooks
        else parse_payment_response(payment_payload)
    )
    payment = await session.scalar(
        select(BillingPayment).where(
            BillingPayment.provider == "yookassa",
            BillingPayment.provider_payment_id == provider_response.provider_payment_id,
        )
    )
    if payment is None:
        metadata = provider_response.raw.get("metadata") or {}
        subscription_id = metadata.get("subscription_id")
        plant_id = metadata.get("plant_id")
        if not subscription_id or not plant_id:
            raise AppError(
                "billing_payment_not_found", "Billing payment not found", status.HTTP_404_NOT_FOUND
            )
        payment = BillingPayment(
            subscription_id=UUID(str(subscription_id)),
            plant_id=UUID(str(plant_id)),
            provider_payment_id=provider_response.provider_payment_id,
            idempotence_key=f"webhook-{provider_response.provider_payment_id}",
            kind=str(metadata.get("payment_kind", "external")),
        )
        session.add(payment)
        await session.flush()

    payment.status = provider_response.status
    payment.paid = provider_response.paid
    payment.amount_value = provider_response.amount_value
    payment.currency = provider_response.currency
    payment.payment_method_id = provider_response.payment_method_id
    payment.refundable = provider_response.refundable
    payment.test = provider_response.test
    payment.raw_payload_json = provider_response.raw
    cancellation = provider_response.raw.get("cancellation_details") or {}
    payment.cancellation_reason = cancellation.get("reason")

    subscription = await session.get(Subscription, payment.subscription_id)
    if subscription is None:
        raise AppError(
            "subscription_not_found", "Subscription not found", status.HTTP_404_NOT_FOUND
        )
    if payload.event == "payment.succeeded" and provider_response.paid:
        activate_subscription_from_payment(
            subscription, payment, provider_response.payment_method_saved
        )
        audit_action = "billing.payment_succeeded"
    elif payload.event == "payment.canceled":
        if subscription.status == "pending_payment":
            subscription.status = "past_due"
        audit_action = "billing.payment_canceled"
    else:
        audit_action = "billing.payment_updated"

    await audit_sink.record(
        session,
        organization_id=payment.plant_id,
        actor_user_id=None,
        action=audit_action,
        object_type="billing_payment",
        object_id=payment.id,
        payload={"event": payload.event, "provider_payment_id": payment.provider_payment_id},
    )
    await session.commit()
    return payment


def activate_subscription_from_payment(
    subscription: Subscription,
    payment: BillingPayment,
    payment_method_saved: bool,
) -> None:
    now = utcnow()
    subscription_expires_at = _as_aware(subscription.expires_at)
    period_start = (
        subscription_expires_at
        if subscription_expires_at and subscription_expires_at > now
        else now
    )
    expires_at = period_start + timedelta(days=subscription.period_days)
    subscription.status = "active"
    subscription.started_at = now
    subscription.expires_at = expires_at
    subscription.next_charge_at = expires_at
    subscription.canceled_at = None
    if payment.payment_method_id and payment_method_saved:
        subscription.yookassa_payment_method_id = payment.payment_method_id
        subscription.auto_renew = True


async def cancel_subscription(session: AsyncSession, *, identity: Identity) -> Subscription:
    ensure_role(identity.role, {"plant_owner"})
    subscription = await get_current_subscription(session, identity=identity)
    subscription.auto_renew = False
    subscription.status = "canceled"
    subscription.canceled_at = utcnow()
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="billing.subscription_canceled",
        object_type="subscription",
        object_id=subscription.id,
    )
    await session.commit()
    return subscription


async def get_subscription_owner(
    session: AsyncSession, *, subscription: Subscription
) -> Organization:
    organization = await session.get(Organization, subscription.plant_id)
    if organization is None:
        raise AppError(
            "organization_not_found", "Organization not found", status.HTTP_404_NOT_FOUND
        )
    return organization
