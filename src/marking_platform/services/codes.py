import csv
import io
from uuid import UUID

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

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
from marking_platform.schemas.codes import CodePoolImportRequest, ReserveCodesRequest
from marking_platform.security import sha256_text
from marking_platform.services.audit import audit_sink
from marking_platform.services.billing import check_subscription_limit, ensure_subscription_active
from marking_platform.services.core import get_order


def normalize_code(raw_code: str) -> str:
    return raw_code.strip()


async def import_code_pool(
    session: AsyncSession, *, identity: Identity, payload: CodePoolImportRequest
) -> CodePool:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    await ensure_subscription_active(session, plant_id=identity.org_id)
    pool = CodePool(
        plant_id=identity.org_id,
        product_id=payload.product_id,
        source=payload.source,
        original_filename=payload.original_filename,
        total_count=0,
        uploaded_by=identity.user_id,
    )
    session.add(pool)
    await session.flush()
    seen: set[str] = set()
    for raw_code in payload.codes:
        normalized = normalize_code(raw_code)
        code_hash = sha256_text(normalized)
        if not normalized or code_hash in seen:
            continue
        seen.add(code_hash)
        existing = await session.scalar(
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
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="codes.imported",
        object_type="code_pool",
        object_id=pool.id,
        payload={"total_count": pool.total_count},
    )
    await session.commit()
    return pool


async def list_code_pools(
    session: AsyncSession,
    *,
    identity: Identity,
    product_id: UUID | None = None,
    status_filter: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[CodePool]:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    stmt = select(CodePool).where(CodePool.plant_id == identity.org_id)
    if product_id:
        stmt = stmt.where(CodePool.product_id == product_id)
    if status_filter:
        stmt = stmt.where(CodePool.status == status_filter)
    result = await session.scalars(
        stmt.order_by(CodePool.created_at.desc()).limit(limit).offset(offset)
    )
    return list(result)


async def get_code_pool(session: AsyncSession, *, identity: Identity, pool_id: UUID) -> CodePool:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    pool = await session.get(CodePool, pool_id)
    if pool is None or pool.plant_id != identity.org_id:
        raise AppError("code_pool_not_found", "Code pool not found", status.HTTP_404_NOT_FOUND)
    return pool


async def get_code_pool_stats(
    session: AsyncSession, *, identity: Identity, pool_id: UUID
) -> dict[str, int]:
    pool = await get_code_pool(session, identity=identity, pool_id=pool_id)
    rows = await session.execute(
        select(MarkCode.status, func.count(MarkCode.id))
        .where(MarkCode.pool_id == pool.id)
        .group_by(MarkCode.status)
    )
    stats = {
        "free": 0,
        "reserved": 0,
        "issued": 0,
        "downloaded": 0,
        "packed": 0,
        "exported": 0,
        "rejected": 0,
        "cancelled": 0,
        "void": 0,
    }
    for code_status, count in rows:
        stats[str(code_status)] = int(count)
    stats["total"] = sum(stats.values())
    return stats


async def reserve_codes(
    session: AsyncSession, *, identity: Identity, order_id: UUID, payload: ReserveCodesRequest
) -> dict:
    ensure_role(identity.role, PLANT_WRITE_ROLES)
    order = await get_order(session, identity=identity, order_id=order_id)
    await ensure_subscription_active(session, plant_id=order.plant_id)
    if order.status not in {"confirmed", "codes_reserved"}:
        raise AppError("invalid_order_status", "Order must be confirmed before reservation")
    requested_total = sum(line.quantity for line in payload.lines)
    await check_subscription_limit(
        session,
        plant_id=order.plant_id,
        limit_type="codes_per_order",
        current_value=max(0, requested_total - 1),
    )
    reserved_total = 0
    for line_payload in payload.lines:
        line = await session.get(ProductionOrderLine, line_payload.order_line_id)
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
        codes = list(await session.scalars(stmt.limit(line_payload.quantity)))
        if len(codes) < line_payload.quantity:
            raise AppError("not_enough_codes", "Not enough free codes for reservation")
        for code in codes:
            code.status = "reserved"
            code.assigned_order_line_id = line.id
            code.issued_to_supplier_id = order.supplier_id
        reserved_total += len(codes)
    order.status = "codes_reserved"
    await audit_sink.record(
        session,
        organization_id=order.plant_id,
        actor_user_id=identity.user_id,
        action="codes.reserved",
        object_type="production_order",
        object_id=order.id,
        payload={"count": reserved_total},
    )
    await session.commit()
    return {"order_id": str(order.id), "status": order.status, "reserved": reserved_total}


async def _codes_for_order(session: AsyncSession, order: ProductionOrder) -> list[MarkCode]:
    line_ids = select(ProductionOrderLine.id).where(ProductionOrderLine.order_id == order.id)
    return list(
        await session.scalars(
            select(MarkCode)
            .where(MarkCode.assigned_order_line_id.in_(line_ids))
            .order_by(MarkCode.created_at.asc())
        )
    )


async def download_order_codes(
    session: AsyncSession,
    *,
    identity: Identity,
    order_id: UUID,
    delimiter: str = ";",
) -> str:
    order = await get_order(session, identity=identity, order_id=order_id)
    await ensure_subscription_active(session, plant_id=order.plant_id)
    if identity.org_type == "supplier" and order.supplier_id != identity.org_id:
        raise AppError(
            "order_not_assigned_to_supplier",
            "Order is not assigned to current supplier",
            status.HTTP_403_FORBIDDEN,
        )
    codes = await _codes_for_order(session, order)
    output = io.StringIO()
    writer = csv.writer(output, delimiter=delimiter)
    for code in codes:
        writer.writerow([code.normalized_code])
        if code.status in {"reserved", "issued"}:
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
    await audit_sink.record(
        session,
        organization_id=order.plant_id,
        actor_user_id=identity.user_id,
        action="codes.downloaded",
        object_type="production_order",
        object_id=order.id,
        payload={"count": len(codes)},
    )
    await session.commit()
    return csv_body
