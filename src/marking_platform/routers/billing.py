from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.config import get_settings
from marking_platform.database import get_session
from marking_platform.errors import AppError
from marking_platform.schemas.billing import (
    BillingChangePlanRequest,
    BillingCheckoutRequest,
    YooKassaWebhookRequest,
)
from marking_platform.schemas.common import DataResponse, PaginationParams, pagination_meta
from marking_platform.serializers import (
    BILLING_PAYMENT_FIELDS,
    BILLING_SUBSCRIPTION_FIELDS,
    model_to_dict,
)
from marking_platform.services import billing as billing_service
from marking_platform.services.yookassa import verify_yookassa_webhook_ip

router = APIRouter(tags=["billing"])


@router.get("/billing/plans", response_model=DataResponse)
async def list_billing_plans(session: AsyncSession = Depends(get_session)) -> dict:
    plans = await billing_service.list_billing_plans(session)
    return {"data": [billing_service.billing_plan_to_response(plan).model_dump() for plan in plans]}


@router.get("/billing/subscription", response_model=DataResponse)
async def get_subscription(
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    subscription = await billing_service.get_current_subscription(session, identity=identity)
    return {"data": model_to_dict(subscription, BILLING_SUBSCRIPTION_FIELDS)}


@router.post("/billing/checkout", response_model=DataResponse, status_code=status.HTTP_201_CREATED)
async def create_checkout(
    payload: BillingCheckoutRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    subscription, payment = await billing_service.create_checkout_payment(
        session,
        identity=identity,
        payload=payload,
    )
    return {
        "data": {
            "subscription": model_to_dict(subscription, BILLING_SUBSCRIPTION_FIELDS),
            "payment": model_to_dict(payment, BILLING_PAYMENT_FIELDS),
        }
    }


@router.post("/billing/subscription/cancel", response_model=DataResponse)
async def cancel_subscription(
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    subscription = await billing_service.cancel_subscription(session, identity=identity)
    return {"data": model_to_dict(subscription, BILLING_SUBSCRIPTION_FIELDS)}


@router.post("/billing/subscription/change-plan", response_model=DataResponse)
async def change_plan(
    payload: BillingChangePlanRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    subscription = await billing_service.change_subscription_plan(
        session,
        identity=identity,
        plan_code=payload.plan_code,
    )
    return {"data": model_to_dict(subscription, BILLING_SUBSCRIPTION_FIELDS)}


@router.post("/billing/subscription/{plant_id}/renew", response_model=DataResponse)
async def renew_subscription(
    plant_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    payment = await billing_service.renew_subscription_for_identity(
        session,
        identity=identity,
        plant_id=plant_id,
    )
    return {"data": model_to_dict(payment, BILLING_PAYMENT_FIELDS)}


@router.get("/billing/payments", response_model=DataResponse)
async def list_payments(
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    payments = await billing_service.list_payments(
        session,
        identity=identity,
        limit=pagination.per_page,
        offset=pagination.offset,
    )
    return {
        "data": [model_to_dict(payment, BILLING_PAYMENT_FIELDS) for payment in payments],
        "meta": pagination_meta(pagination, len(payments)),
    }


@router.get("/billing/payments/{payment_id}", response_model=DataResponse)
async def get_payment(
    payment_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    payment = await billing_service.get_payment(session, identity=identity, payment_id=payment_id)
    return {"data": model_to_dict(payment, BILLING_PAYMENT_FIELDS)}


@router.post("/billing/webhooks/yookassa", response_model=DataResponse)
async def yookassa_webhook(
    request: Request,
    payload: YooKassaWebhookRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    settings = get_settings()
    client_ip = request.client.host if request.client else ""
    if settings.yookassa_verify_ip and not verify_yookassa_webhook_ip(client_ip):
        raise AppError("forbidden", "Webhook from unknown IP", status.HTTP_403_FORBIDDEN)
    payment = await billing_service.apply_yookassa_webhook(session, payload=payload)
    return {"data": model_to_dict(payment, BILLING_PAYMENT_FIELDS)}
