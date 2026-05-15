from datetime import timedelta
from uuid import UUID

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from marking_platform.auth_context import Identity
from marking_platform.config import Settings, get_settings
from marking_platform.errors import AppError
from marking_platform.models import BillingPayment, Organization, Subscription
from marking_platform.permissions import ensure_role
from marking_platform.schemas import (
    BillingCheckoutRequest,
    BillingPlanResponse,
    YooKassaWebhookRequest,
)
from marking_platform.security import new_token, utcnow
from marking_platform.services.audit import audit_sink
from marking_platform.services.yookassa import (
    YooKassaGateway,
    parse_payment_response,
    yookassa_gateway,
)


def monthly_plan(settings: Settings | None = None) -> BillingPlanResponse:
    cfg = settings or get_settings()
    return BillingPlanResponse(
        code="starter_monthly",
        name="Starter Monthly",
        amount_value=f"{cfg.subscription_monthly_price_rub:.2f}",
        currency="RUB",
        period_days=cfg.subscription_period_days,
        description="Подписка на платформу маркировки на месяц",
    )


def get_or_create_subscription(session: Session, *, plant_id: UUID) -> Subscription:
    subscription = session.scalar(select(Subscription).where(Subscription.plant_id == plant_id))
    if subscription:
        return subscription
    plan = monthly_plan()
    subscription = Subscription(
        plant_id=plant_id,
        plan_code=plan.code,
        status="trial",
        amount_value=plan.amount_value,
        currency=plan.currency,
        period_days=plan.period_days,
    )
    session.add(subscription)
    session.flush()
    return subscription


def get_current_subscription(session: Session, *, identity: Identity) -> Subscription:
    if identity.org_type != "plant":
        raise AppError(
            "forbidden", "Only plant organizations have subscriptions", status.HTTP_403_FORBIDDEN
        )
    return get_or_create_subscription(session, plant_id=identity.org_id)


def ensure_subscription_active(session: Session, *, plant_id: UUID) -> None:
    subscription = get_or_create_subscription(session, plant_id=plant_id)
    now = utcnow()
    if subscription.status in {"trial", "active"} and (
        subscription.expires_at is None or subscription.expires_at > now
    ):
        return
    raise AppError(
        "subscription_inactive", "Active subscription is required", status.HTTP_402_PAYMENT_REQUIRED
    )


def create_checkout_payment(
    session: Session,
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
    plan = monthly_plan(cfg)
    if payload.plan_code != plan.code:
        raise AppError("unknown_billing_plan", "Unknown billing plan", status.HTTP_404_NOT_FOUND)

    subscription = get_or_create_subscription(session, plant_id=identity.org_id)
    subscription.plan_code = plan.code
    subscription.amount_value = plan.amount_value
    subscription.currency = plan.currency
    subscription.period_days = plan.period_days
    subscription.status = "pending_payment"
    session.flush()

    idempotence_key = f"sub-initial-{subscription.id}-{new_token()}"
    return_url = payload.return_url or f"{cfg.public_app_url}/billing/return"
    provider_response = provider.create_initial_subscription_payment(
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
    session.flush()
    audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="billing.checkout_created",
        object_type="billing_payment",
        object_id=payment.id,
        payload={"provider_payment_id": provider_response.provider_payment_id},
    )
    session.commit()
    return subscription, payment


def create_recurring_charge(
    session: Session,
    *,
    plant_id: UUID,
    gateway: YooKassaGateway | None = None,
) -> BillingPayment:
    provider = gateway or yookassa_gateway
    subscription = get_or_create_subscription(session, plant_id=plant_id)
    if not subscription.auto_renew or not subscription.yookassa_payment_method_id:
        raise AppError("subscription_autopay_disabled", "Subscription autopay is disabled")
    if subscription.status not in {"active", "past_due"}:
        raise AppError("subscription_inactive", "Subscription is not renewable")

    idempotence_key = f"sub-renew-{subscription.id}-{new_token()}"
    response = provider.create_recurring_payment(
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
    session.commit()
    return payment


def apply_yookassa_webhook(
    session: Session,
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
        provider.get_payment(provider_payment_id)
        if cfg.yookassa_verify_webhooks
        else parse_payment_response(payment_payload)
    )
    payment = session.scalar(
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
        session.flush()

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

    subscription = session.get(Subscription, payment.subscription_id)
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

    audit_sink.record(
        session,
        organization_id=payment.plant_id,
        actor_user_id=None,
        action=audit_action,
        object_type="billing_payment",
        object_id=payment.id,
        payload={"event": payload.event, "provider_payment_id": payment.provider_payment_id},
    )
    session.commit()
    return payment


def activate_subscription_from_payment(
    subscription: Subscription,
    payment: BillingPayment,
    payment_method_saved: bool,
) -> None:
    now = utcnow()
    period_start = (
        subscription.expires_at
        if subscription.expires_at and subscription.expires_at > now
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


def cancel_subscription(session: Session, *, identity: Identity) -> Subscription:
    ensure_role(identity.role, {"plant_owner"})
    subscription = get_current_subscription(session, identity=identity)
    subscription.auto_renew = False
    subscription.status = "canceled"
    subscription.canceled_at = utcnow()
    audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="billing.subscription_canceled",
        object_type="subscription",
        object_id=subscription.id,
    )
    session.commit()
    return subscription


def get_subscription_owner(session: Session, *, subscription: Subscription) -> Organization:
    organization = session.get(Organization, subscription.plant_id)
    if organization is None:
        raise AppError(
            "organization_not_found", "Organization not found", status.HTTP_404_NOT_FOUND
        )
    return organization
