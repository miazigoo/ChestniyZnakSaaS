from uuid import UUID

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from marking_platform.auth_context import Identity
from marking_platform.errors import AppError
from marking_platform.models import (
    Organization,
    PackagingRule,
    PartnerLink,
    Product,
    ProductionOrder,
    ProductionOrderLine,
)
from marking_platform.permissions import (
    PLANT_READ_ROLES,
    PLANT_WRITE_ROLES,
    SUPPLIER_ROLES,
    ensure_role,
)
from marking_platform.schemas import (
    OrderCreateRequest,
    PackagingRuleCreateRequest,
    PartnerInviteRequest,
    ProductCreateRequest,
    ProductUpdateRequest,
)
from marking_platform.services.audit import audit_sink
from marking_platform.services.billing import ensure_subscription_active


def _plant_id_for(identity: Identity, order: ProductionOrder | None = None) -> UUID:
    if identity.org_type == "plant":
        return identity.org_id
    if order is None:
        raise AppError(
            "forbidden", "Supplier access requires assigned order", status.HTTP_403_FORBIDDEN
        )
    if order.supplier_id != identity.org_id:
        raise AppError(
            "order_not_assigned_to_supplier",
            "Order is not assigned to current supplier",
            status.HTTP_403_FORBIDDEN,
        )
    return order.plant_id


def active_partner_link(session: Session, *, plant_id: UUID, supplier_id: UUID) -> PartnerLink:
    link = session.scalar(
        select(PartnerLink).where(
            PartnerLink.plant_id == plant_id,
            PartnerLink.supplier_id == supplier_id,
            PartnerLink.status == "active",
        )
    )
    if link is None:
        raise AppError(
            "partner_link_inactive", "Supplier link is not active", status.HTTP_403_FORBIDDEN
        )
    return link


def invite_partner(
    session: Session, *, identity: Identity, payload: PartnerInviteRequest
) -> PartnerLink:
    ensure_role(identity.role, {"plant_owner", "plant_manager"})
    if identity.org_type != "plant":
        raise AppError("forbidden", "Only plant can invite suppliers", status.HTTP_403_FORBIDDEN)
    if payload.supplier_id:
        supplier = session.get(Organization, payload.supplier_id)
        if supplier is None or supplier.type != "supplier":
            raise AppError("supplier_not_found", "Supplier not found", status.HTTP_404_NOT_FOUND)
    else:
        supplier = Organization(
            type="supplier",
            name=payload.supplier_name or payload.supplier_email or "Invited supplier",
        )
        session.add(supplier)
        session.flush()

    existing = session.scalar(
        select(PartnerLink).where(
            PartnerLink.plant_id == identity.org_id,
            PartnerLink.supplier_id == supplier.id,
        )
    )
    if existing:
        return existing
    link = PartnerLink(
        plant_id=identity.org_id, supplier_id=supplier.id, created_by=identity.user_id
    )
    session.add(link)
    audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="partner.invited",
        object_type="partner_link",
        object_id=link.id,
        payload={"supplier_id": str(supplier.id)},
    )
    session.commit()
    return link


def accept_partner(session: Session, *, identity: Identity, partner_link_id: UUID) -> PartnerLink:
    ensure_role(identity.role, {"supplier_admin"})
    link = session.get(PartnerLink, partner_link_id)
    if link is None or link.supplier_id != identity.org_id:
        raise AppError(
            "partner_link_not_found", "Partner link not found", status.HTTP_404_NOT_FOUND
        )
    link.status = "active"
    audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="partner.accepted",
        object_type="partner_link",
        object_id=link.id,
    )
    session.commit()
    return link


def list_partners(session: Session, *, identity: Identity) -> list[PartnerLink]:
    if identity.org_type == "plant":
        return list(
            session.scalars(select(PartnerLink).where(PartnerLink.plant_id == identity.org_id))
        )
    return list(
        session.scalars(select(PartnerLink).where(PartnerLink.supplier_id == identity.org_id))
    )


def create_product(
    session: Session, *, identity: Identity, payload: ProductCreateRequest
) -> Product:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    ensure_subscription_active(session, plant_id=identity.org_id)
    product = Product(plant_id=identity.org_id, **payload.model_dump())
    session.add(product)
    session.flush()
    audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="product.created",
        object_type="product",
        object_id=product.id,
    )
    session.commit()
    return product


def list_products(session: Session, *, identity: Identity) -> list[Product]:
    if identity.org_type == "plant":
        ensure_role(identity.role, PLANT_READ_ROLES)
        plant_id = identity.org_id
    else:
        ensure_role(identity.role, SUPPLIER_ROLES)
        plant_ids = select(PartnerLink.plant_id).where(
            PartnerLink.supplier_id == identity.org_id,
            PartnerLink.status == "active",
        )
        return list(session.scalars(select(Product).where(Product.plant_id.in_(plant_ids))))
    return list(session.scalars(select(Product).where(Product.plant_id == plant_id)))


def update_product(
    session: Session,
    *,
    identity: Identity,
    product_id: UUID,
    payload: ProductUpdateRequest,
) -> Product:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    product = session.get(Product, product_id)
    if product is None or product.plant_id != identity.org_id:
        raise AppError("product_not_found", "Product not found", status.HTTP_404_NOT_FOUND)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(product, key, value)
    session.commit()
    return product


def create_packaging_rule(
    session: Session,
    *,
    identity: Identity,
    payload: PackagingRuleCreateRequest,
) -> PackagingRule:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    ensure_subscription_active(session, plant_id=identity.org_id)
    product = session.get(Product, payload.product_id)
    if product is None or product.plant_id != identity.org_id:
        raise AppError("product_not_found", "Product not found", status.HTTP_404_NOT_FOUND)
    rule = PackagingRule(plant_id=identity.org_id, **payload.model_dump())
    session.add(rule)
    session.flush()
    audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="packaging_rule.created",
        object_type="packaging_rule",
        object_id=rule.id,
    )
    session.commit()
    return rule


def list_packaging_rules(session: Session, *, identity: Identity) -> list[PackagingRule]:
    if identity.org_type == "plant":
        plant_ids = [identity.org_id]
    else:
        plant_ids = list(
            session.scalars(
                select(PartnerLink.plant_id).where(
                    PartnerLink.supplier_id == identity.org_id,
                    PartnerLink.status == "active",
                )
            )
        )
    return list(session.scalars(select(PackagingRule).where(PackagingRule.plant_id.in_(plant_ids))))


def create_order(
    session: Session, *, identity: Identity, payload: OrderCreateRequest
) -> ProductionOrder:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    ensure_subscription_active(session, plant_id=identity.org_id)
    link = active_partner_link(session, plant_id=identity.org_id, supplier_id=payload.supplier_id)
    order = ProductionOrder(
        plant_id=identity.org_id,
        supplier_id=payload.supplier_id,
        partner_link_id=link.id,
        order_number=payload.order_number,
        external_number=payload.external_number,
        planned_date=payload.planned_date,
        deadline_at=payload.deadline_at,
        created_by=identity.user_id,
    )
    session.add(order)
    session.flush()
    for line in payload.lines:
        product = session.get(Product, line.product_id)
        if product is None or product.plant_id != identity.org_id:
            raise AppError("product_not_found", "Product not found", status.HTTP_404_NOT_FOUND)
        session.add(
            ProductionOrderLine(order_id=order.id, plant_id=identity.org_id, **line.model_dump())
        )
    audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="order.created",
        object_type="production_order",
        object_id=order.id,
    )
    session.commit()
    return order


def list_orders(
    session: Session, *, identity: Identity, status_filter: str | None = None
) -> list[ProductionOrder]:
    stmt = select(ProductionOrder)
    if identity.org_type == "plant":
        stmt = stmt.where(ProductionOrder.plant_id == identity.org_id)
    else:
        stmt = stmt.where(ProductionOrder.supplier_id == identity.org_id)
    if status_filter:
        stmt = stmt.where(ProductionOrder.status == status_filter)
    return list(session.scalars(stmt.order_by(ProductionOrder.created_at.desc())))


def get_order(session: Session, *, identity: Identity, order_id: UUID) -> ProductionOrder:
    order = session.get(ProductionOrder, order_id)
    if order is None:
        raise AppError("order_not_found", "Order not found", status.HTTP_404_NOT_FOUND)
    _plant_id_for(identity, order)
    return order


def confirm_order(session: Session, *, identity: Identity, order_id: UUID) -> ProductionOrder:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    order = get_order(session, identity=identity, order_id=order_id)
    if order.status != "draft":
        raise AppError("invalid_order_status", "Only draft order can be confirmed")
    order.status = "confirmed"
    audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="order.confirmed",
        object_type="production_order",
        object_id=order.id,
    )
    session.commit()
    return order


def cancel_order(session: Session, *, identity: Identity, order_id: UUID) -> ProductionOrder:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    order = get_order(session, identity=identity, order_id=order_id)
    if order.status in {"closed", "cancelled"}:
        raise AppError("invalid_order_status", "Order cannot be cancelled")
    order.status = "cancelled"
    session.commit()
    return order
