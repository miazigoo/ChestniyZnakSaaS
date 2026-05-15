import csv
import io
from uuid import UUID

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from marking_platform.auth_context import Identity
from marking_platform.errors import AppError
from marking_platform.models import (
    CodeDownloadLog,
    CodePool,
    MarkCode,
    ProductionOrder,
    ProductionOrderLine,
)
from marking_platform.permissions import PLANT_WRITE_ROLES, ensure_role
from marking_platform.schemas import CodePoolImportRequest, ReserveCodesRequest
from marking_platform.security import sha256_text
from marking_platform.services.audit import audit_sink
from marking_platform.services.billing import ensure_subscription_active
from marking_platform.services.core import get_order


def normalize_code(raw_code: str) -> str:
    return raw_code.strip()


def import_code_pool(
    session: Session, *, identity: Identity, payload: CodePoolImportRequest
) -> CodePool:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    ensure_subscription_active(session, plant_id=identity.org_id)
    pool = CodePool(
        plant_id=identity.org_id,
        product_id=payload.product_id,
        source=payload.source,
        original_filename=payload.original_filename,
        total_count=0,
        uploaded_by=identity.user_id,
    )
    session.add(pool)
    session.flush()
    seen: set[str] = set()
    for raw_code in payload.codes:
        normalized = normalize_code(raw_code)
        code_hash = sha256_text(normalized)
        if not normalized or code_hash in seen:
            continue
        seen.add(code_hash)
        existing = session.scalar(
            select(MarkCode).where(
                MarkCode.plant_id == identity.org_id,
                MarkCode.code_hash == code_hash,
            )
        )
        if existing:
            continue
        session.add(
            MarkCode(
                pool_id=pool.id,
                plant_id=identity.org_id,
                product_id=payload.product_id,
                raw_code=raw_code,
                normalized_code=normalized,
                code_hash=code_hash,
            )
        )
        pool.total_count += 1
    audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="codes.imported",
        object_type="code_pool",
        object_id=pool.id,
        payload={"total_count": pool.total_count},
    )
    session.commit()
    return pool


def reserve_codes(
    session: Session, *, identity: Identity, order_id: UUID, payload: ReserveCodesRequest
) -> dict:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    order = get_order(session, identity=identity, order_id=order_id)
    ensure_subscription_active(session, plant_id=order.plant_id)
    if order.status not in {"confirmed", "codes_reserved"}:
        raise AppError("invalid_order_status", "Order must be confirmed before reservation")
    reserved_total = 0
    for line_payload in payload.lines:
        line = session.get(ProductionOrderLine, line_payload.order_line_id)
        if line is None or line.order_id != order.id:
            raise AppError(
                "order_line_not_found", "Order line not found", status.HTTP_404_NOT_FOUND
            )
        stmt = select(MarkCode).where(
            MarkCode.plant_id == order.plant_id,
            MarkCode.product_id == line.product_id,
            MarkCode.status == "free",
        )
        if line_payload.pool_id:
            stmt = stmt.where(MarkCode.pool_id == line_payload.pool_id)
        codes = list(session.scalars(stmt.limit(line_payload.quantity)))
        if len(codes) < line_payload.quantity:
            raise AppError("not_enough_codes", "Not enough free codes for reservation")
        for code in codes:
            code.status = "reserved"
            code.assigned_order_line_id = line.id
            code.issued_to_supplier_id = order.supplier_id
        reserved_total += len(codes)
    order.status = "codes_reserved"
    audit_sink.record(
        session,
        organization_id=order.plant_id,
        actor_user_id=identity.user_id,
        action="codes.reserved",
        object_type="production_order",
        object_id=order.id,
        payload={"count": reserved_total},
    )
    session.commit()
    return {"order_id": str(order.id), "status": order.status, "reserved": reserved_total}


def _codes_for_order(session: Session, order: ProductionOrder) -> list[MarkCode]:
    line_ids = select(ProductionOrderLine.id).where(ProductionOrderLine.order_id == order.id)
    return list(
        session.scalars(
            select(MarkCode)
            .where(MarkCode.assigned_order_line_id.in_(line_ids))
            .order_by(MarkCode.created_at.asc())
        )
    )


def download_order_codes(
    session: Session,
    *,
    identity: Identity,
    order_id: UUID,
    delimiter: str = ";",
) -> str:
    order = get_order(session, identity=identity, order_id=order_id)
    ensure_subscription_active(session, plant_id=order.plant_id)
    if identity.org_type == "supplier" and order.supplier_id != identity.org_id:
        raise AppError(
            "order_not_assigned_to_supplier",
            "Order is not assigned to current supplier",
            status.HTTP_403_FORBIDDEN,
        )
    codes = _codes_for_order(session, order)
    output = io.StringIO()
    writer = csv.writer(output, delimiter=delimiter)
    for code in codes:
        writer.writerow([code.normalized_code])
        if code.status == "reserved":
            code.status = "downloaded"
    csv_body = output.getvalue()
    session.add(
        CodeDownloadLog(
            plant_id=order.plant_id,
            supplier_id=order.supplier_id,
            order_id=order.id,
            requested_by=identity.user_id,
            delimiter=delimiter,
            row_count=len(codes),
            checksum=sha256_text(csv_body),
        )
    )
    audit_sink.record(
        session,
        organization_id=order.plant_id,
        actor_user_id=identity.user_id,
        action="codes.downloaded",
        object_type="production_order",
        object_id=order.id,
        payload={"count": len(codes)},
    )
    session.commit()
    return csv_body
