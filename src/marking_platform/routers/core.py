from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.database import get_session
from marking_platform.schemas.common import DataResponse, PaginationParams, pagination_meta
from marking_platform.schemas.core import (
    OrderAssignSupplierRequest,
    OrderCreateRequest,
    PackagingRuleCreateRequest,
    PackagingRuleUpdateRequest,
    PartnerInviteRequest,
    ProductCreateRequest,
    ProductUpdateRequest,
)
from marking_platform.serializers import (
    PARTNER_FIELDS,
    PRODUCT_FIELDS,
    RULE_FIELDS,
    model_to_dict,
    order_to_dict,
)
from marking_platform.services import core as core_service

router = APIRouter(tags=["core"])


@router.post("/partners/invite", response_model=DataResponse, status_code=status.HTTP_201_CREATED)
async def invite_partner(
    payload: PartnerInviteRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    link = await core_service.invite_partner(session, identity=identity, payload=payload)
    return {"data": model_to_dict(link, PARTNER_FIELDS)}


@router.post("/partners/{partner_link_id}/accept", response_model=DataResponse)
async def accept_partner(
    partner_link_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    link = await core_service.accept_partner(
        session, identity=identity, partner_link_id=partner_link_id
    )
    return {"data": model_to_dict(link, PARTNER_FIELDS)}


@router.get("/partners", response_model=DataResponse)
async def list_partners(
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    links = await core_service.list_partners(
        session, identity=identity, limit=pagination.per_page, offset=pagination.offset
    )
    return {
        "data": [model_to_dict(link, PARTNER_FIELDS) for link in links],
        "meta": pagination_meta(pagination, len(links)),
    }


@router.post("/products", response_model=DataResponse, status_code=status.HTTP_201_CREATED)
async def create_product(
    payload: ProductCreateRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    product = await core_service.create_product(session, identity=identity, payload=payload)
    return {"data": model_to_dict(product, PRODUCT_FIELDS)}


@router.get("/products", response_model=DataResponse)
async def list_products(
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    sort: str = Query(default="created_at"),
    order: str = Query(default="desc"),
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    products = await core_service.list_products(
        session,
        identity=identity,
        status_filter=status_filter,
        search=search,
        sort=sort,
        order=order,
        limit=pagination.per_page,
        offset=pagination.offset,
    )
    return {
        "data": [model_to_dict(product, PRODUCT_FIELDS) for product in products],
        "meta": pagination_meta(pagination, len(products)),
    }


@router.patch("/products/{product_id}", response_model=DataResponse)
async def update_product(
    product_id: UUID,
    payload: ProductUpdateRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    product = await core_service.update_product(
        session,
        identity=identity,
        product_id=product_id,
        payload=payload,
    )
    return {"data": model_to_dict(product, PRODUCT_FIELDS)}


@router.post("/products/{product_id}/archive", response_model=DataResponse)
async def archive_product(
    product_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    product = await core_service.archive_product(session, identity=identity, product_id=product_id)
    return {"data": model_to_dict(product, PRODUCT_FIELDS)}


@router.post("/packaging-rules", response_model=DataResponse, status_code=status.HTTP_201_CREATED)
async def create_packaging_rule(
    payload: PackagingRuleCreateRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    rule = await core_service.create_packaging_rule(session, identity=identity, payload=payload)
    return {"data": model_to_dict(rule, RULE_FIELDS)}


@router.get("/packaging-rules", response_model=DataResponse)
async def list_packaging_rules(
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    rules = await core_service.list_packaging_rules(
        session, identity=identity, limit=pagination.per_page, offset=pagination.offset
    )
    return {
        "data": [model_to_dict(rule, RULE_FIELDS) for rule in rules],
        "meta": pagination_meta(pagination, len(rules)),
    }


@router.get("/packaging-rules/{rule_id}", response_model=DataResponse)
async def get_packaging_rule(
    rule_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    rule = await core_service.get_packaging_rule(session, identity=identity, rule_id=rule_id)
    return {"data": model_to_dict(rule, RULE_FIELDS)}


@router.patch("/packaging-rules/{rule_id}", response_model=DataResponse)
async def update_packaging_rule(
    rule_id: UUID,
    payload: PackagingRuleUpdateRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    rule = await core_service.update_packaging_rule(
        session,
        identity=identity,
        rule_id=rule_id,
        payload=payload,
    )
    return {"data": model_to_dict(rule, RULE_FIELDS)}


@router.delete("/packaging-rules/{rule_id}", response_model=DataResponse)
async def deactivate_packaging_rule(
    rule_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    rule = await core_service.deactivate_packaging_rule(
        session,
        identity=identity,
        rule_id=rule_id,
    )
    return {"data": model_to_dict(rule, RULE_FIELDS)}


@router.post("/orders", response_model=DataResponse, status_code=status.HTTP_201_CREATED)
async def create_order(
    payload: OrderCreateRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    order = await core_service.create_order(session, identity=identity, payload=payload)
    return {"data": order_to_dict(order)}


@router.get("/orders", response_model=DataResponse)
async def list_orders(
    status_filter: str | None = Query(default=None, alias="status"),
    supplier_id: UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    search: str | None = Query(default=None),
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    orders = await core_service.list_orders(
        session,
        identity=identity,
        status_filter=status_filter,
        supplier_id=supplier_id,
        date_from=date_from,
        date_to=date_to,
        search=search,
        limit=pagination.per_page,
        offset=pagination.offset,
    )
    return {
        "data": [order_to_dict(order) for order in orders],
        "meta": pagination_meta(pagination, len(orders)),
    }


@router.get("/orders/{order_id}", response_model=DataResponse)
async def get_order(
    order_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    order = await core_service.get_order(session, identity=identity, order_id=order_id)
    return {"data": order_to_dict(order)}


@router.get("/orders/{order_id}/stats", response_model=DataResponse)
async def get_order_stats(
    order_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    stats = await core_service.get_order_stats(session, identity=identity, order_id=order_id)
    return {"data": stats}


@router.post("/orders/{order_id}/confirm", response_model=DataResponse)
async def confirm_order(
    order_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    order = await core_service.confirm_order(session, identity=identity, order_id=order_id)
    return {"data": order_to_dict(order)}


@router.post("/orders/{order_id}/cancel", response_model=DataResponse)
async def cancel_order(
    order_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    order = await core_service.cancel_order(session, identity=identity, order_id=order_id)
    return {"data": order_to_dict(order)}


@router.post("/orders/{order_id}/assign-supplier", response_model=DataResponse)
async def assign_supplier(
    order_id: UUID,
    payload: OrderAssignSupplierRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    order = await core_service.assign_supplier(
        session,
        identity=identity,
        order_id=order_id,
        supplier_id=payload.supplier_id,
    )
    return {"data": order_to_dict(order)}


@router.post("/orders/{order_id}/issue-to-supplier", response_model=DataResponse)
async def issue_order_to_supplier(
    order_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    order = await core_service.issue_order_to_supplier(
        session, identity=identity, order_id=order_id
    )
    return {"data": order_to_dict(order)}
