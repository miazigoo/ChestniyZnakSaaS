from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.database import get_session
from marking_platform.schemas import (
    DataResponse,
    OrderAssignSupplierRequest,
    OrderCreateRequest,
    PackagingRuleCreateRequest,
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
def invite_partner(
    payload: PartnerInviteRequest,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    link = core_service.invite_partner(session, identity=identity, payload=payload)
    return {"data": model_to_dict(link, PARTNER_FIELDS)}


@router.post("/partners/{partner_link_id}/accept", response_model=DataResponse)
def accept_partner(
    partner_link_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    link = core_service.accept_partner(session, identity=identity, partner_link_id=partner_link_id)
    return {"data": model_to_dict(link, PARTNER_FIELDS)}


@router.get("/partners", response_model=DataResponse)
def list_partners(
    identity: Identity = Depends(get_current_identity), session: Session = Depends(get_session)
) -> dict:
    links = core_service.list_partners(session, identity=identity)
    return {"data": [model_to_dict(link, PARTNER_FIELDS) for link in links]}


@router.post("/products", response_model=DataResponse, status_code=status.HTTP_201_CREATED)
def create_product(
    payload: ProductCreateRequest,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    product = core_service.create_product(session, identity=identity, payload=payload)
    return {"data": model_to_dict(product, PRODUCT_FIELDS)}


@router.get("/products", response_model=DataResponse)
def list_products(
    identity: Identity = Depends(get_current_identity), session: Session = Depends(get_session)
) -> dict:
    products = core_service.list_products(session, identity=identity)
    return {"data": [model_to_dict(product, PRODUCT_FIELDS) for product in products]}


@router.patch("/products/{product_id}", response_model=DataResponse)
def update_product(
    product_id: UUID,
    payload: ProductUpdateRequest,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    product = core_service.update_product(
        session,
        identity=identity,
        product_id=product_id,
        payload=payload,
    )
    return {"data": model_to_dict(product, PRODUCT_FIELDS)}


@router.post("/packaging-rules", response_model=DataResponse, status_code=status.HTTP_201_CREATED)
def create_packaging_rule(
    payload: PackagingRuleCreateRequest,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    rule = core_service.create_packaging_rule(session, identity=identity, payload=payload)
    return {"data": model_to_dict(rule, RULE_FIELDS)}


@router.get("/packaging-rules", response_model=DataResponse)
def list_packaging_rules(
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    rules = core_service.list_packaging_rules(session, identity=identity)
    return {"data": [model_to_dict(rule, RULE_FIELDS) for rule in rules]}


@router.post("/orders", response_model=DataResponse, status_code=status.HTTP_201_CREATED)
def create_order(
    payload: OrderCreateRequest,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    order = core_service.create_order(session, identity=identity, payload=payload)
    return {"data": order_to_dict(order)}


@router.get("/orders", response_model=DataResponse)
def list_orders(
    status_filter: str | None = Query(default=None, alias="status"),
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    orders = core_service.list_orders(session, identity=identity, status_filter=status_filter)
    return {"data": [order_to_dict(order) for order in orders]}


@router.get("/orders/{order_id}", response_model=DataResponse)
def get_order(
    order_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    order = core_service.get_order(session, identity=identity, order_id=order_id)
    return {"data": order_to_dict(order)}


@router.post("/orders/{order_id}/confirm", response_model=DataResponse)
def confirm_order(
    order_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    order = core_service.confirm_order(session, identity=identity, order_id=order_id)
    return {"data": order_to_dict(order)}


@router.post("/orders/{order_id}/cancel", response_model=DataResponse)
def cancel_order(
    order_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: Session = Depends(get_session),
) -> dict:
    order = core_service.cancel_order(session, identity=identity, order_id=order_id)
    return {"data": order_to_dict(order)}


@router.post("/orders/{order_id}/assign-supplier", response_model=DataResponse)
def assign_supplier(_: UUID, __: OrderAssignSupplierRequest) -> dict:
    return {"data": {"status": "planned", "message": "Supplier reassignment is tracked for v0.2"}}
