from datetime import date, datetime, timezone
from uuid import UUID

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from marking_platform.auth_context import Identity
from marking_platform.errors import AppError
from marking_platform.models import (
    MarkCode,
    Organization,
    PackageUnit,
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
from marking_platform.schemas.core import (
    OrderCreateRequest,
    PackagingRuleCreateRequest,
    PackagingRuleUpdateRequest,
    PartnerInviteRequest,
    ProductCreateRequest,
    ProductUpdateRequest,
)
from marking_platform.services.audit import audit_sink
from marking_platform.services.billing import check_subscription_limit, ensure_subscription_active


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


async def active_partner_link(
    session: AsyncSession, *, plant_id: UUID, supplier_id: UUID
) -> PartnerLink:
    link = await session.scalar(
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


async def invite_partner(
    session: AsyncSession, *, identity: Identity, payload: PartnerInviteRequest
) -> PartnerLink:
    ensure_role(identity.role, {"plant_owner", "plant_manager"})
    if identity.org_type != "plant":
        raise AppError("forbidden", "Only plant can invite suppliers", status.HTTP_403_FORBIDDEN)
    current_suppliers = await session.scalar(
        select(func.count(PartnerLink.id)).where(
            PartnerLink.plant_id == identity.org_id,
            PartnerLink.status.in_(["invited", "active"]),
        )
    )
    await check_subscription_limit(
        session,
        plant_id=identity.org_id,
        limit_type="suppliers",
        current_value=int(current_suppliers or 0),
    )
    if payload.supplier_id:
        supplier = await session.get(Organization, payload.supplier_id)
        if supplier is None or supplier.type != "supplier":
            raise AppError("supplier_not_found", "Supplier not found", status.HTTP_404_NOT_FOUND)
    else:
        supplier = Organization(
            type="supplier",
            name=payload.supplier_name or payload.supplier_email or "Invited supplier",
        )
        session.add(supplier)
        await session.flush()

    existing = await session.scalar(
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
    await session.flush()
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="partner.invited",
        object_type="partner_link",
        object_id=link.id,
        payload={"supplier_id": str(supplier.id)},
    )
    await session.commit()
    return link


async def accept_partner(
    session: AsyncSession, *, identity: Identity, partner_link_id: UUID
) -> PartnerLink:
    ensure_role(identity.role, {"supplier_admin"})
    link = await session.get(PartnerLink, partner_link_id)
    if link is None or link.supplier_id != identity.org_id:
        raise AppError(
            "partner_link_not_found", "Partner link not found", status.HTTP_404_NOT_FOUND
        )
    link.status = "active"
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="partner.accepted",
        object_type="partner_link",
        object_id=link.id,
    )
    await session.commit()
    return link


async def list_partners(
    session: AsyncSession, *, identity: Identity, limit: int = 20, offset: int = 0
) -> list[PartnerLink]:
    if identity.org_type == "plant":
        result = await session.scalars(
            select(PartnerLink)
            .where(PartnerLink.plant_id == identity.org_id)
            .limit(limit)
            .offset(offset)
        )
    else:
        result = await session.scalars(
            select(PartnerLink)
            .where(PartnerLink.supplier_id == identity.org_id)
            .limit(limit)
            .offset(offset)
        )
    return list(result)


async def create_product(
    session: AsyncSession, *, identity: Identity, payload: ProductCreateRequest
) -> Product:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    await ensure_subscription_active(session, plant_id=identity.org_id)
    product = Product(plant_id=identity.org_id, **payload.model_dump())
    session.add(product)
    await session.flush()
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="product.created",
        object_type="product",
        object_id=product.id,
    )
    await session.commit()
    return product


async def list_products(
    session: AsyncSession,
    *,
    identity: Identity,
    status_filter: str | None = None,
    search: str | None = None,
    sort: str = "created_at",
    order: str = "desc",
    limit: int = 20,
    offset: int = 0,
) -> list[Product]:
    sort_columns = {
        "created_at": Product.created_at,
        "name": Product.name,
        "sku": Product.sku,
        "status": Product.status,
    }
    sort_column = sort_columns.get(sort, Product.created_at)
    order_by = sort_column.asc() if order == "asc" else sort_column.desc()
    if identity.org_type == "plant":
        ensure_role(identity.role, PLANT_READ_ROLES)
        stmt = select(Product).where(Product.plant_id == identity.org_id)
        if status_filter:
            stmt = stmt.where(Product.status == status_filter)
        if search:
            pattern = f"%{search}%"
            stmt = stmt.where(or_(Product.name.ilike(pattern), Product.sku.ilike(pattern)))
        result = await session.scalars(stmt.order_by(order_by).limit(limit).offset(offset))
    else:
        ensure_role(identity.role, SUPPLIER_ROLES)
        plant_ids = select(PartnerLink.plant_id).where(
            PartnerLink.supplier_id == identity.org_id,
            PartnerLink.status == "active",
        )
        stmt = select(Product).where(Product.plant_id.in_(plant_ids))
        if status_filter:
            stmt = stmt.where(Product.status == status_filter)
        if search:
            pattern = f"%{search}%"
            stmt = stmt.where(or_(Product.name.ilike(pattern), Product.sku.ilike(pattern)))
        result = await session.scalars(stmt.order_by(order_by).limit(limit).offset(offset))
    return list(result)


async def update_product(
    session: AsyncSession,
    *,
    identity: Identity,
    product_id: UUID,
    payload: ProductUpdateRequest,
) -> Product:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    product = await session.get(Product, product_id)
    if product is None or product.plant_id != identity.org_id:
        raise AppError("product_not_found", "Product not found", status.HTTP_404_NOT_FOUND)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(product, key, value)
    await session.commit()
    return product


async def archive_product(
    session: AsyncSession,
    *,
    identity: Identity,
    product_id: UUID,
) -> Product:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    product = await session.get(Product, product_id)
    if product is None or product.plant_id != identity.org_id:
        raise AppError("product_not_found", "Product not found", status.HTTP_404_NOT_FOUND)
    active_orders = await session.scalar(
        select(func.count(ProductionOrderLine.id))
        .join(ProductionOrder, ProductionOrder.id == ProductionOrderLine.order_id)
        .where(
            ProductionOrderLine.product_id == product.id,
            ProductionOrder.status.in_(
                [
                    "draft",
                    "confirmed",
                    "codes_reserved",
                    "issued_to_supplier",
                    "in_progress",
                    "packing_complete",
                    "ready_for_export",
                ]
            ),
        )
    )
    if active_orders:
        raise AppError("product_has_active_orders", "Product has active orders")
    product.status = "archived"
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="product.archived",
        object_type="product",
        object_id=product.id,
    )
    await session.commit()
    return product


async def create_packaging_rule(
    session: AsyncSession,
    *,
    identity: Identity,
    payload: PackagingRuleCreateRequest,
) -> PackagingRule:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    await ensure_subscription_active(session, plant_id=identity.org_id)
    product = await session.get(Product, payload.product_id)
    if product is None or product.plant_id != identity.org_id:
        raise AppError("product_not_found", "Product not found", status.HTTP_404_NOT_FOUND)
    if payload.package_type not in {"box", "pallet", "container", "other"}:
        raise AppError("validation_error", "Unsupported package type")
    if payload.code_type not in {"sscc", "custom"}:
        raise AppError("validation_error", "Unsupported code type")
    if payload.parent_package_type and payload.parent_package_type == payload.package_type:
        raise AppError("validation_error", "Parent package type must differ from package type")
    duplicate = await session.scalar(
        select(PackagingRule).where(
            PackagingRule.plant_id == identity.org_id,
            PackagingRule.product_id == payload.product_id,
            PackagingRule.package_type == payload.package_type,
            PackagingRule.is_active.is_(True),
        )
    )
    if duplicate:
        raise AppError(
            "packaging_rule_already_exists",
            "Active packaging rule already exists for product and package type",
            status.HTTP_409_CONFLICT,
        )
    rule = PackagingRule(plant_id=identity.org_id, **payload.model_dump())
    session.add(rule)
    await session.flush()
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="packaging_rule.created",
        object_type="packaging_rule",
        object_id=rule.id,
    )
    await session.commit()
    return rule


async def list_packaging_rules(
    session: AsyncSession, *, identity: Identity, limit: int = 20, offset: int = 0
) -> list[PackagingRule]:
    if identity.org_type == "plant":
        plant_ids = [identity.org_id]
    else:
        plant_ids_result = await session.scalars(
            select(PartnerLink.plant_id).where(
                PartnerLink.supplier_id == identity.org_id,
                PartnerLink.status == "active",
            )
        )
        plant_ids = list(plant_ids_result)
    result = await session.scalars(
        select(PackagingRule)
        .where(PackagingRule.plant_id.in_(plant_ids))
        .limit(limit)
        .offset(offset)
    )
    return list(result)


async def get_packaging_rule(
    session: AsyncSession, *, identity: Identity, rule_id: UUID
) -> PackagingRule:
    rule = await session.get(PackagingRule, rule_id)
    if rule is None:
        raise AppError(
            "packaging_rule_not_found", "Packaging rule not found", status.HTTP_404_NOT_FOUND
        )
    if identity.org_type == "plant":
        if rule.plant_id != identity.org_id:
            raise AppError(
                "packaging_rule_not_found", "Packaging rule not found", status.HTTP_404_NOT_FOUND
            )
    else:
        await active_partner_link(session, plant_id=rule.plant_id, supplier_id=identity.org_id)
    return rule


async def update_packaging_rule(
    session: AsyncSession,
    *,
    identity: Identity,
    rule_id: UUID,
    payload: PackagingRuleUpdateRequest,
) -> PackagingRule:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    rule = await get_packaging_rule(session, identity=identity, rule_id=rule_id)
    if rule.plant_id != identity.org_id:
        raise AppError("forbidden", "Access denied", status.HTTP_403_FORBIDDEN)
    values = payload.model_dump(exclude_unset=True)
    package_type = values.get("package_type", rule.package_type)
    code_type = values.get("code_type", rule.code_type)
    parent_package_type = values.get("parent_package_type", rule.parent_package_type)
    if package_type not in {"box", "pallet", "container", "other"}:
        raise AppError("validation_error", "Unsupported package type")
    if code_type not in {"sscc", "custom"}:
        raise AppError("validation_error", "Unsupported code type")
    if parent_package_type and parent_package_type == package_type:
        raise AppError("validation_error", "Parent package type must differ from package type")
    for key, value in values.items():
        setattr(rule, key, value)
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="packaging_rule.updated",
        object_type="packaging_rule",
        object_id=rule.id,
        payload=values,
    )
    await session.commit()
    return rule


async def deactivate_packaging_rule(
    session: AsyncSession, *, identity: Identity, rule_id: UUID
) -> PackagingRule:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    rule = await get_packaging_rule(session, identity=identity, rule_id=rule_id)
    if rule.plant_id != identity.org_id:
        raise AppError("forbidden", "Access denied", status.HTTP_403_FORBIDDEN)
    rule.is_active = False
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="packaging_rule.deactivated",
        object_type="packaging_rule",
        object_id=rule.id,
    )
    await session.commit()
    return rule


async def create_order(
    session: AsyncSession, *, identity: Identity, payload: OrderCreateRequest
) -> ProductionOrder:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    await ensure_subscription_active(session, plant_id=identity.org_id)
    month_start = datetime.now(timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    orders_this_month = await session.scalar(
        select(func.count(ProductionOrder.id)).where(
            ProductionOrder.plant_id == identity.org_id,
            ProductionOrder.created_at >= month_start,
        )
    )
    await check_subscription_limit(
        session,
        plant_id=identity.org_id,
        limit_type="orders_per_month",
        current_value=int(orders_this_month or 0),
    )
    link = await active_partner_link(
        session, plant_id=identity.org_id, supplier_id=payload.supplier_id
    )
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
    await session.flush()
    for line in payload.lines:
        product = await session.get(Product, line.product_id)
        if product is None or product.plant_id != identity.org_id:
            raise AppError("product_not_found", "Product not found", status.HTTP_404_NOT_FOUND)
        session.add(
            ProductionOrderLine(order_id=order.id, plant_id=identity.org_id, **line.model_dump())
        )
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="order.created",
        object_type="production_order",
        object_id=order.id,
    )
    await session.commit()
    return await get_order(session, identity=identity, order_id=order.id)


async def list_orders(
    session: AsyncSession,
    *,
    identity: Identity,
    status_filter: str | None = None,
    supplier_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    search: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[ProductionOrder]:
    stmt = select(ProductionOrder).options(selectinload(ProductionOrder.lines))
    if identity.org_type == "plant":
        stmt = stmt.where(ProductionOrder.plant_id == identity.org_id)
    else:
        stmt = stmt.where(ProductionOrder.supplier_id == identity.org_id)
    if status_filter:
        stmt = stmt.where(ProductionOrder.status == status_filter)
    if supplier_id and identity.org_type == "plant":
        stmt = stmt.where(ProductionOrder.supplier_id == supplier_id)
    if date_from:
        stmt = stmt.where(ProductionOrder.planned_date >= date_from)
    if date_to:
        stmt = stmt.where(ProductionOrder.planned_date <= date_to)
    if search:
        pattern = f"%{search}%"
        stmt = stmt.where(
            or_(
                ProductionOrder.order_number.ilike(pattern),
                ProductionOrder.external_number.ilike(pattern),
            )
        )
    result = await session.scalars(
        stmt.order_by(ProductionOrder.created_at.desc()).limit(limit).offset(offset)
    )
    return list(result)


async def get_order(
    session: AsyncSession, *, identity: Identity, order_id: UUID
) -> ProductionOrder:
    order = await session.scalar(
        select(ProductionOrder)
        .options(selectinload(ProductionOrder.lines))
        .where(ProductionOrder.id == order_id)
    )
    if order is None:
        raise AppError("order_not_found", "Order not found", status.HTTP_404_NOT_FOUND)
    _plant_id_for(identity, order)
    return order


async def confirm_order(
    session: AsyncSession, *, identity: Identity, order_id: UUID
) -> ProductionOrder:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    order = await get_order(session, identity=identity, order_id=order_id)
    if order.status != "draft":
        raise AppError("invalid_order_status", "Only draft order can be confirmed")
    order.status = "confirmed"
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="order.confirmed",
        object_type="production_order",
        object_id=order.id,
    )
    await session.commit()
    return order


async def get_order_stats(session: AsyncSession, *, identity: Identity, order_id: UUID) -> dict:
    order = await get_order(session, identity=identity, order_id=order_id)
    code_rows = await session.execute(
        select(MarkCode.status, func.count(MarkCode.id))
        .join(ProductionOrderLine, ProductionOrderLine.id == MarkCode.assigned_order_line_id)
        .where(ProductionOrderLine.order_id == order.id)
        .group_by(MarkCode.status)
    )
    code_counts = {str(code_status): int(count) for code_status, count in code_rows}
    package_rows = await session.execute(
        select(PackageUnit.status, func.count(PackageUnit.id))
        .where(PackageUnit.order_id == order.id)
        .group_by(PackageUnit.status)
    )
    package_counts = {str(package_status): int(count) for package_status, count in package_rows}
    total_codes = sum(line.required_code_quantity for line in order.lines)
    packed = code_counts.get("packed", 0) + code_counts.get("exported", 0)
    completion_percent = round((packed / total_codes) * 100, 2) if total_codes else 0.0
    return {
        "total_codes": total_codes,
        "free": code_counts.get("free", 0),
        "reserved": code_counts.get("reserved", 0),
        "issued": code_counts.get("issued", 0),
        "downloaded": code_counts.get("downloaded", 0),
        "packed": code_counts.get("packed", 0),
        "exported": code_counts.get("exported", 0),
        "packages_open": package_counts.get("open", 0) + package_counts.get("reopened", 0),
        "packages_closed": package_counts.get("closed", 0),
        "completion_percent": completion_percent,
    }


async def cancel_order(
    session: AsyncSession, *, identity: Identity, order_id: UUID
) -> ProductionOrder:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    order = await get_order(session, identity=identity, order_id=order_id)
    if order.status in {"closed", "cancelled"}:
        raise AppError("invalid_order_status", "Order cannot be cancelled")
    order.status = "cancelled"
    await session.commit()
    return order


async def assign_supplier(
    session: AsyncSession,
    *,
    identity: Identity,
    order_id: UUID,
    supplier_id: UUID,
) -> ProductionOrder:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    order = await get_order(session, identity=identity, order_id=order_id)
    if order.status not in {"draft", "confirmed"}:
        raise AppError(
            "invalid_order_status",
            "Supplier can be changed only before code reservation",
        )
    link = await active_partner_link(session, plant_id=order.plant_id, supplier_id=supplier_id)
    order.supplier_id = supplier_id
    order.partner_link_id = link.id
    await audit_sink.record(
        session,
        organization_id=order.plant_id,
        actor_user_id=identity.user_id,
        action="order.supplier_assigned",
        object_type="production_order",
        object_id=order.id,
        payload={"supplier_id": str(supplier_id)},
    )
    await session.commit()
    return order


async def issue_order_to_supplier(
    session: AsyncSession,
    *,
    identity: Identity,
    order_id: UUID,
) -> ProductionOrder:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    order = await get_order(session, identity=identity, order_id=order_id)
    if order.status != "codes_reserved":
        raise AppError(
            "invalid_order_status",
            "Order must have reserved codes before issuing to supplier",
        )
    for line in order.lines:
        reserved_count = await session.scalar(
            select(func.count(MarkCode.id)).where(
                MarkCode.assigned_order_line_id == line.id,
                MarkCode.status.in_(["reserved", "issued", "downloaded", "packed", "exported"]),
            )
        )
        if int(reserved_count or 0) < line.required_code_quantity:
            raise AppError(
                "insufficient_codes",
                "Order line has insufficient reserved codes",
                details={
                    "line_id": str(line.id),
                    "required": line.required_code_quantity,
                    "reserved": int(reserved_count or 0),
                },
            )
    reserved_codes = await session.scalars(
        select(MarkCode).where(
            MarkCode.assigned_order_line_id.in_([line.id for line in order.lines]),
            MarkCode.status == "reserved",
        )
    )
    for code in reserved_codes:
        code.status = "issued"
    order.status = "issued_to_supplier"
    await audit_sink.record(
        session,
        organization_id=order.plant_id,
        actor_user_id=identity.user_id,
        action="order.issued_to_supplier",
        object_type="production_order",
        object_id=order.id,
    )
    await session.commit()
    return order
