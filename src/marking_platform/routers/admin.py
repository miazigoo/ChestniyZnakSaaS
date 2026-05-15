from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.database import get_session
from marking_platform.schemas.admin import AdminSubscriptionActionRequest
from marking_platform.schemas.common import DataResponse, PaginationParams, pagination_meta
from marking_platform.serializers import (
    ADMIN_SUBSCRIPTION_FIELDS,
    AUDIT_LOG_FIELDS,
    BILLING_PAYMENT_FIELDS,
    ORG_FIELDS,
    model_to_dict,
)
from marking_platform.services import admin as admin_service

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/organizations", response_model=DataResponse)
async def list_organizations(
    organization_type: str | None = Query(default=None, alias="type"),
    organization_status: str | None = Query(default=None, alias="status"),
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    organizations = await admin_service.list_organizations(
        session,
        identity=identity,
        organization_type=organization_type,
        organization_status=organization_status,
        limit=pagination.per_page,
        offset=pagination.offset,
    )
    return {
        "data": [model_to_dict(organization, ORG_FIELDS) for organization in organizations],
        "meta": pagination_meta(pagination, len(organizations)),
    }


@router.get("/organizations/{organization_id}", response_model=DataResponse)
async def get_organization(
    organization_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    organization = await admin_service.get_organization(
        session, identity=identity, organization_id=organization_id
    )
    return {"data": model_to_dict(organization, ORG_FIELDS)}


@router.post("/organizations/{organization_id}/suspend", response_model=DataResponse)
async def suspend_organization(
    organization_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    organization = await admin_service.suspend_organization(
        session, identity=identity, organization_id=organization_id
    )
    return {"data": model_to_dict(organization, ORG_FIELDS)}


@router.post("/organizations/{organization_id}/activate", response_model=DataResponse)
async def activate_organization(
    organization_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    organization = await admin_service.activate_organization(
        session, identity=identity, organization_id=organization_id
    )
    return {"data": model_to_dict(organization, ORG_FIELDS)}


@router.delete(
    "/organizations/{organization_id}",
    response_model=DataResponse,
    status_code=status.HTTP_200_OK,
)
async def delete_organization(
    organization_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    organization = await admin_service.delete_organization(
        session, identity=identity, organization_id=organization_id
    )
    return {"data": model_to_dict(organization, ORG_FIELDS)}


@router.get("/subscriptions", response_model=DataResponse)
async def list_subscriptions(
    subscription_status: str | None = Query(default=None, alias="status"),
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    subscriptions = await admin_service.list_subscriptions(
        session,
        identity=identity,
        subscription_status=subscription_status,
        limit=pagination.per_page,
        offset=pagination.offset,
    )
    return {
        "data": [
            model_to_dict(subscription, ADMIN_SUBSCRIPTION_FIELDS) for subscription in subscriptions
        ],
        "meta": pagination_meta(pagination, len(subscriptions)),
    }


@router.get("/subscriptions/{subscription_id}", response_model=DataResponse)
async def get_subscription(
    subscription_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    subscription = await admin_service.get_subscription(
        session, identity=identity, subscription_id=subscription_id
    )
    return {"data": model_to_dict(subscription, ADMIN_SUBSCRIPTION_FIELDS)}


@router.post("/subscriptions/{subscription_id}/extend", response_model=DataResponse)
async def extend_subscription(
    subscription_id: UUID,
    payload: AdminSubscriptionActionRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    subscription = await admin_service.extend_subscription(
        session,
        identity=identity,
        subscription_id=subscription_id,
        days=payload.days,
        reason=payload.reason,
    )
    return {"data": model_to_dict(subscription, ADMIN_SUBSCRIPTION_FIELDS)}


@router.post("/subscriptions/{subscription_id}/activate", response_model=DataResponse)
async def activate_subscription(
    subscription_id: UUID,
    payload: AdminSubscriptionActionRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    subscription = await admin_service.activate_subscription(
        session,
        identity=identity,
        subscription_id=subscription_id,
        days=payload.days,
        reason=payload.reason,
    )
    return {"data": model_to_dict(subscription, ADMIN_SUBSCRIPTION_FIELDS)}


@router.get("/billing/payments", response_model=DataResponse)
async def list_payments(
    payment_status: str | None = Query(default=None, alias="status"),
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    payments = await admin_service.list_payments(
        session,
        identity=identity,
        payment_status=payment_status,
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
    payment = await admin_service.get_payment(session, identity=identity, payment_id=payment_id)
    return {"data": model_to_dict(payment, BILLING_PAYMENT_FIELDS)}


@router.get("/stats", response_model=DataResponse)
async def get_stats(
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    return {"data": await admin_service.get_stats(session, identity=identity)}


@router.get("/audit/logs", response_model=DataResponse)
async def list_audit_logs(
    organization_id: UUID | None = Query(default=None, alias="org_id"),
    action: str | None = Query(default=None),
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    logs = await admin_service.list_audit_logs(
        session,
        identity=identity,
        organization_id=organization_id,
        action=action,
        limit=pagination.per_page,
        offset=pagination.offset,
    )
    return {
        "data": [model_to_dict(log, AUDIT_LOG_FIELDS) for log in logs],
        "meta": pagination_meta(pagination, len(logs)),
    }
