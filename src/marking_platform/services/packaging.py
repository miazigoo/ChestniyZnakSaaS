from datetime import timedelta
from uuid import UUID

from fastapi import status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity
from marking_platform.errors import AppError
from marking_platform.models import (
    IdempotencyKey,
    MarkCode,
    PackageItem,
    PackageUnit,
    PackagingRule,
    ProductionOrder,
    ProductionOrderLine,
)
from marking_platform.permissions import PACKAGING_ROLES, PLANT_WRITE_ROLES, ensure_role
from marking_platform.schemas.packaging import OpenPackageRequest
from marking_platform.security import sha256_text, utcnow
from marking_platform.services.audit import audit_sink
from marking_platform.services.billing import ensure_subscription_active
from marking_platform.services.core import get_order


async def _capacity_for(session: AsyncSession, payload: OpenPackageRequest) -> int | None:
    if payload.capacity_override:
        return payload.capacity_override
    if not payload.order_line_id:
        return None
    line = await session.get(ProductionOrderLine, payload.order_line_id)
    if line is None or line.packaging_rule_id is None:
        return None
    rule = await session.get(PackagingRule, line.packaging_rule_id)
    return rule.capacity if rule else None


async def open_package(
    session: AsyncSession, *, identity: Identity, payload: OpenPackageRequest
) -> PackageUnit:
    ensure_role(identity.role, PACKAGING_ROLES)
    order = await get_order(session, identity=identity, order_id=payload.order_id)
    await ensure_subscription_active(session, plant_id=order.plant_id)
    if order.status == "issued_to_supplier":
        order.status = "in_progress"
    package = PackageUnit(
        plant_id=order.plant_id,
        order_id=order.id,
        order_line_id=payload.order_line_id,
        package_type=payload.package_type,
        code_type=payload.code_type,
        code_value=payload.code_value,
        capacity=await _capacity_for(session, payload),
        created_by=identity.user_id,
    )
    session.add(package)
    await session.flush()
    await audit_sink.record(
        session,
        organization_id=order.plant_id,
        actor_user_id=identity.user_id,
        actor_device_id=identity.device_id,
        action="package.opened",
        object_type="package_unit",
        object_id=package.id,
    )
    await session.commit()
    return package


async def _ensure_not_idempotent_replay(
    session: AsyncSession,
    *,
    identity: Identity,
    key: str | None,
    fingerprint: str,
) -> tuple[dict | None, IdempotencyKey | None]:
    if not key:
        return None, None
    existing = await session.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.organization_id == identity.org_id,
            IdempotencyKey.key == key,
        )
    )
    if existing and existing.request_fingerprint == fingerprint:
        return existing.response_body, existing
    if existing:
        raise AppError("idempotency_conflict", "Idempotency key payload mismatch")
    created = IdempotencyKey(
        organization_id=identity.org_id,
        key=key,
        request_fingerprint=fingerprint,
        expires_at=utcnow() + timedelta(hours=24),
    )
    session.add(created)
    return None, created


async def scan_code(
    session: AsyncSession,
    *,
    identity: Identity,
    package_id: UUID,
    mark_code: str,
    idempotency_key: str | None = None,
) -> dict:
    ensure_role(identity.role, PACKAGING_ROLES)
    fingerprint = sha256_text(f"{package_id}:{mark_code}")
    replay, idempotency_record = await _ensure_not_idempotent_replay(
        session,
        identity=identity,
        key=idempotency_key,
        fingerprint=fingerprint,
    )
    if replay is not None:
        return replay
    package = await session.get(PackageUnit, package_id)
    if package is None:
        raise AppError("package_not_found", "Package not found", status.HTTP_404_NOT_FOUND)
    order = await get_order(session, identity=identity, order_id=package.order_id)
    await ensure_subscription_active(session, plant_id=order.plant_id)
    if package.status not in {"open", "reopened"}:
        raise AppError("package_is_not_open", "Package is not open")
    if package.capacity is not None and package.current_count >= package.capacity:
        raise AppError("package_capacity_exceeded", "Package capacity exceeded")

    normalized = mark_code.strip()
    code = await session.scalar(
        select(MarkCode).where(
            MarkCode.plant_id == package.plant_id,
            MarkCode.code_hash == sha256_text(normalized),
        )
    )
    if code is None:
        raise AppError("mark_code_not_found", "Mark code not found", status.HTTP_404_NOT_FOUND)
    if code.package_unit_id is not None or code.status == "packed":
        raise AppError("mark_code_already_packed", "Mark code already packed into another package")
    if package.order_line_id and code.assigned_order_line_id != package.order_line_id:
        raise AppError("mark_code_wrong_order", "Mark code does not belong to package order line")

    code.status = "packed"
    code.package_unit_id = package.id
    package.current_count += 1
    session.add(
        PackageItem(
            plant_id=package.plant_id,
            package_unit_id=package.id,
            mark_code_id=code.id,
            scanned_by_user_id=identity.user_id,
            scanned_by_device_id=identity.device_id,
        )
    )
    result = {
        "package_id": str(package.id),
        "accepted": True,
        "current_count": package.current_count,
        "capacity": package.capacity,
        "is_full": package.capacity is not None and package.current_count >= package.capacity,
    }
    if idempotency_record:
        idempotency_record.response_code = 200
        idempotency_record.response_body = result
    await audit_sink.record(
        session,
        organization_id=package.plant_id,
        actor_user_id=identity.user_id,
        actor_device_id=identity.device_id,
        action="code.packed",
        object_type="mark_code",
        object_id=code.id,
        payload={"package_id": str(package.id)},
    )
    await session.commit()
    return result


async def scan_batch(
    session: AsyncSession,
    *,
    identity: Identity,
    package_id: UUID,
    events: list,
) -> dict:
    accepted = 0
    rejected = 0
    results = []
    for event in events:
        try:
            result = await scan_code(
                session,
                identity=identity,
                package_id=package_id,
                mark_code=event.mark_code,
                idempotency_key=event.event_id,
            )
            accepted += 1
            results.append({"event_id": event.event_id, "status": "accepted", **result})
        except AppError as exc:
            rejected += 1
            results.append(
                {
                    "event_id": event.event_id,
                    "status": "rejected",
                    "error_code": exc.code,
                    "error_message": exc.message,
                }
            )
    package = await session.get(PackageUnit, package_id)
    return {
        "accepted": accepted,
        "rejected": rejected,
        "current_count": package.current_count if package else 0,
        "capacity": package.capacity if package else None,
        "results": results,
    }


async def close_package(
    session: AsyncSession, *, identity: Identity, package_id: UUID
) -> PackageUnit:
    ensure_role(identity.role, PACKAGING_ROLES)
    package = await session.get(PackageUnit, package_id)
    if package is None:
        raise AppError("package_not_found", "Package not found", status.HTTP_404_NOT_FOUND)
    order = await get_order(session, identity=identity, order_id=package.order_id)
    await ensure_subscription_active(session, plant_id=order.plant_id)
    if package.status not in {"open", "reopened"}:
        raise AppError("package_is_not_open", "Package is not open")
    if package.capacity is not None and package.current_count < package.capacity:
        line = (
            await session.get(ProductionOrderLine, package.order_line_id)
            if package.order_line_id
            else None
        )
        rule = (
            await session.get(PackagingRule, line.packaging_rule_id)
            if line and line.packaging_rule_id
            else None
        )
        if rule and not rule.allow_partial_fill:
            raise AppError(
                "package_not_full",
                "Package must be full before closing",
                details={"current_count": package.current_count, "capacity": package.capacity},
            )
    package.status = "closed"
    package.closed_at = utcnow()
    remaining = await session.scalar(
        select(MarkCode.id)
        .join(ProductionOrderLine, ProductionOrderLine.id == MarkCode.assigned_order_line_id)
        .where(
            ProductionOrderLine.order_id == order.id,
            MarkCode.status.in_(["reserved", "issued", "downloaded"]),
        )
        .limit(1)
    )
    if remaining is None and order.status in {"issued_to_supplier", "in_progress"}:
        order.status = "packing_complete"
    await audit_sink.record(
        session,
        organization_id=package.plant_id,
        actor_user_id=identity.user_id,
        actor_device_id=identity.device_id,
        action="package.closed",
        object_type="package_unit",
        object_id=package.id,
    )
    await session.commit()
    return package


async def list_packages(
    session: AsyncSession,
    *,
    identity: Identity,
    order_id: UUID | None = None,
    status_filter: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[PackageUnit]:
    stmt = select(PackageUnit)
    if identity.org_type == "plant":
        stmt = stmt.where(PackageUnit.plant_id == identity.org_id)
    else:
        stmt = stmt.where(
            PackageUnit.order_id.in_(
                select(ProductionOrder.id).where(ProductionOrder.supplier_id == identity.org_id)
            )
        )
    if order_id:
        order = await get_order(session, identity=identity, order_id=order_id)
        stmt = stmt.where(PackageUnit.order_id == order.id)
    if status_filter:
        stmt = stmt.where(PackageUnit.status == status_filter)
    result = await session.scalars(
        stmt.order_by(PackageUnit.created_at.desc()).limit(limit).offset(offset)
    )
    return list(result)


async def get_package(
    session: AsyncSession, *, identity: Identity, package_id: UUID
) -> PackageUnit:
    package = await session.get(PackageUnit, package_id)
    if package is None:
        raise AppError("package_not_found", "Package not found", status.HTTP_404_NOT_FOUND)
    await get_order(session, identity=identity, order_id=package.order_id)
    return package


async def list_package_items(
    session: AsyncSession,
    *,
    identity: Identity,
    package_id: UUID,
    limit: int = 20,
    offset: int = 0,
) -> list[MarkCode]:
    package = await get_package(session, identity=identity, package_id=package_id)
    result = await session.scalars(
        select(MarkCode)
        .join(PackageItem, PackageItem.mark_code_id == MarkCode.id)
        .where(PackageItem.package_unit_id == package.id)
        .order_by(PackageItem.scanned_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result)


async def reopen_package(
    session: AsyncSession,
    *,
    identity: Identity,
    package_id: UUID,
    reason: str,
) -> PackageUnit:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    package = await get_package(session, identity=identity, package_id=package_id)
    if package.status != "closed":
        raise AppError("package_is_not_closed", "Only closed package can be reopened")
    packed_codes = await session.scalars(
        select(MarkCode).where(MarkCode.package_unit_id == package.id, MarkCode.status == "packed")
    )
    for code in packed_codes:
        code.status = "reserved"
        code.package_unit_id = None
    await session.execute(delete(PackageItem).where(PackageItem.package_unit_id == package.id))
    package.status = "reopened"
    package.current_count = 0
    package.closed_at = None
    await audit_sink.record(
        session,
        organization_id=package.plant_id,
        actor_user_id=identity.user_id,
        action="package.reopened",
        object_type="package_unit",
        object_id=package.id,
        payload={"reason": reason},
    )
    await session.commit()
    return package


async def attach_parent(
    session: AsyncSession,
    *,
    identity: Identity,
    package_id: UUID,
    parent_package_id: UUID,
) -> PackageUnit:
    child = await session.get(PackageUnit, package_id)
    parent = await session.get(PackageUnit, parent_package_id)
    if child is None or parent is None or child.plant_id != parent.plant_id:
        raise AppError("package_not_found", "Package not found", status.HTTP_404_NOT_FOUND)
    order = await get_order(session, identity=identity, order_id=child.order_id)
    await ensure_subscription_active(session, plant_id=order.plant_id)
    cursor = parent
    while cursor.parent_id:
        if cursor.parent_id == child.id:
            raise AppError("package_cycle_detected", "Package hierarchy cycle detected")
        next_parent = await session.get(PackageUnit, cursor.parent_id)
        if next_parent is None:
            break
        cursor = next_parent
    child.parent_id = parent.id
    await session.commit()
    return child
