from datetime import timedelta
from uuid import UUID

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from marking_platform.auth_context import Identity
from marking_platform.errors import AppError
from marking_platform.models import (
    IdempotencyKey,
    MarkCode,
    PackageItem,
    PackageUnit,
    PackagingRule,
    ProductionOrderLine,
)
from marking_platform.permissions import PACKAGING_ROLES, ensure_role
from marking_platform.schemas import OpenPackageRequest
from marking_platform.security import sha256_text, utcnow
from marking_platform.services.audit import audit_sink
from marking_platform.services.billing import ensure_subscription_active
from marking_platform.services.core import get_order


def _capacity_for(session: Session, payload: OpenPackageRequest) -> int | None:
    if payload.capacity_override:
        return payload.capacity_override
    if not payload.order_line_id:
        return None
    line = session.get(ProductionOrderLine, payload.order_line_id)
    if line is None or line.packaging_rule_id is None:
        return None
    rule = session.get(PackagingRule, line.packaging_rule_id)
    return rule.capacity if rule else None


def open_package(
    session: Session, *, identity: Identity, payload: OpenPackageRequest
) -> PackageUnit:
    ensure_role(identity.role, PACKAGING_ROLES)
    order = get_order(session, identity=identity, order_id=payload.order_id)
    ensure_subscription_active(session, plant_id=order.plant_id)
    package = PackageUnit(
        plant_id=order.plant_id,
        order_id=order.id,
        order_line_id=payload.order_line_id,
        package_type=payload.package_type,
        code_type=payload.code_type,
        code_value=payload.code_value,
        capacity=_capacity_for(session, payload),
        created_by=identity.user_id,
    )
    session.add(package)
    audit_sink.record(
        session,
        organization_id=order.plant_id,
        actor_user_id=identity.user_id,
        actor_device_id=identity.device_id,
        action="package.opened",
        object_type="package_unit",
        object_id=package.id,
    )
    session.commit()
    return package


def _ensure_not_idempotent_replay(
    session: Session,
    *,
    identity: Identity,
    key: str | None,
    fingerprint: str,
) -> tuple[dict | None, IdempotencyKey | None]:
    if not key:
        return None, None
    existing = session.scalar(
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


def scan_code(
    session: Session,
    *,
    identity: Identity,
    package_id: UUID,
    mark_code: str,
    idempotency_key: str | None = None,
) -> dict:
    ensure_role(identity.role, PACKAGING_ROLES)
    fingerprint = sha256_text(f"{package_id}:{mark_code}")
    replay, idempotency_record = _ensure_not_idempotent_replay(
        session,
        identity=identity,
        key=idempotency_key,
        fingerprint=fingerprint,
    )
    if replay is not None:
        return replay
    package = session.get(PackageUnit, package_id)
    if package is None:
        raise AppError("package_not_found", "Package not found", status.HTTP_404_NOT_FOUND)
    order = get_order(session, identity=identity, order_id=package.order_id)
    ensure_subscription_active(session, plant_id=order.plant_id)
    if package.status != "open":
        raise AppError("package_is_not_open", "Package is not open")
    if package.capacity is not None and package.current_count >= package.capacity:
        raise AppError("package_capacity_exceeded", "Package capacity exceeded")

    normalized = mark_code.strip()
    code = session.scalar(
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
    audit_sink.record(
        session,
        organization_id=package.plant_id,
        actor_user_id=identity.user_id,
        actor_device_id=identity.device_id,
        action="code.packed",
        object_type="mark_code",
        object_id=code.id,
        payload={"package_id": str(package.id)},
    )
    session.commit()
    return result


def close_package(session: Session, *, identity: Identity, package_id: UUID) -> PackageUnit:
    ensure_role(identity.role, PACKAGING_ROLES)
    package = session.get(PackageUnit, package_id)
    if package is None:
        raise AppError("package_not_found", "Package not found", status.HTTP_404_NOT_FOUND)
    order = get_order(session, identity=identity, order_id=package.order_id)
    ensure_subscription_active(session, plant_id=order.plant_id)
    if package.status != "open":
        raise AppError("package_is_not_open", "Package is not open")
    package.status = "closed"
    package.closed_at = utcnow()
    audit_sink.record(
        session,
        organization_id=package.plant_id,
        actor_user_id=identity.user_id,
        actor_device_id=identity.device_id,
        action="package.closed",
        object_type="package_unit",
        object_id=package.id,
    )
    session.commit()
    return package


def attach_parent(
    session: Session,
    *,
    identity: Identity,
    package_id: UUID,
    parent_package_id: UUID,
) -> PackageUnit:
    child = session.get(PackageUnit, package_id)
    parent = session.get(PackageUnit, parent_package_id)
    if child is None or parent is None or child.plant_id != parent.plant_id:
        raise AppError("package_not_found", "Package not found", status.HTTP_404_NOT_FOUND)
    order = get_order(session, identity=identity, order_id=child.order_id)
    ensure_subscription_active(session, plant_id=order.plant_id)
    cursor = parent
    while cursor.parent_id:
        if cursor.parent_id == child.id:
            raise AppError("package_cycle_detected", "Package hierarchy cycle detected")
        next_parent = session.get(PackageUnit, cursor.parent_id)
        if next_parent is None:
            break
        cursor = next_parent
    child.parent_id = parent.id
    session.commit()
    return child
