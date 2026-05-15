from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.database import get_session
from marking_platform.schemas import BillingCheckoutRequest, DataResponse, YooKassaWebhookRequest
from marking_platform.serializers import (
    BILLING_PAYMENT_FIELDS,
    BILLING_SUBSCRIPTION_FIELDS,
    model_to_dict,
)
from marking_platform.services import billing as billing_service

router = APIRouter(tags=["billing"])


@router.get("/billing/plans", response_model=DataResponse)
def list_billing_plans() -> dict:
    return {"data": [billing_service.monthly_plan().model_dump()]}


@router.get("/billing/subscription", response_model=DataResponse)
def get_subscription(
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    subscription = billing_service.get_current_subscription(session, identity=identity)
    return {"data": model_to_dict(subscription, BILLING_SUBSCRIPTION_FIELDS)}


@router.post("/billing/checkout", response_model=DataResponse, status_code=status.HTTP_201_CREATED)
def create_checkout(
    payload: BillingCheckoutRequest,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    subscription, payment = billing_service.create_checkout_payment(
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
def cancel_subscription(
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    subscription = billing_service.cancel_subscription(session, identity=identity)
    return {"data": model_to_dict(subscription, BILLING_SUBSCRIPTION_FIELDS)}


@router.post("/billing/subscription/{plant_id}/renew", response_model=DataResponse)
def renew_subscription(
    plant_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    if identity.role != "platform_super_admin" and identity.org_id != plant_id:
        from marking_platform.errors import AppError

        raise AppError("forbidden", "Access denied", status.HTTP_403_FORBIDDEN)
    payment = billing_service.create_recurring_charge(session, plant_id=plant_id)
    return {"data": model_to_dict(payment, BILLING_PAYMENT_FIELDS)}


@router.post("/billing/webhooks/yookassa", response_model=DataResponse)
def yookassa_webhook(
    payload: YooKassaWebhookRequest,
    session: Session = Depends(get_session),
) -> dict:
    payment = billing_service.apply_yookassa_webhook(session, payload=payload)
    return {"data": model_to_dict(payment, BILLING_PAYMENT_FIELDS)}
