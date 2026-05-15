import csv
import io
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity
from marking_platform.models import ExportLog, MarkCode, Organization, PackageUnit
from marking_platform.schemas.exports import ExportRequest
from marking_platform.security import sha256_text, utcnow
from marking_platform.services.audit import audit_sink
from marking_platform.services.billing import ensure_subscription_active
from marking_platform.services.core import get_order


async def build_order_mapping_csv(
    session: AsyncSession,
    *,
    identity: Identity,
    order_id: UUID,
    payload: ExportRequest | None,
) -> tuple[ExportLog, str, bytes]:
    order = await get_order(session, identity=identity, order_id=order_id)
    await ensure_subscription_active(session, plant_id=order.plant_id)
    if payload is None:
        organization = await session.get(Organization, order.plant_id)
        settings = (organization.settings_json or {}).get("export", {}) if organization else {}
        payload = ExportRequest(
            delimiter=settings.get("delimiter", ";"),
            encoding=settings.get("encoding", "utf-8"),
            include_header=settings.get("include_header", False),
            columns=settings.get("column_order", ["mark_code", "package_code"]),
        )
    rows = list(
        await session.execute(
            select(MarkCode.normalized_code, PackageUnit.code_value)
            .join(PackageUnit, PackageUnit.id == MarkCode.package_unit_id)
            .where(PackageUnit.order_id == order.id)
            .order_by(PackageUnit.code_value.asc(), MarkCode.created_at.asc())
        )
    )
    output = io.StringIO()
    writer = csv.writer(output, delimiter=payload.delimiter)
    if payload.include_header:
        writer.writerow(payload.columns)
    for mark_code, package_code in rows:
        writer.writerow([mark_code, package_code])
    body = output.getvalue()
    raw_body = body.encode(payload.encoding, errors="replace")
    checksum = sha256_text(body)
    existing_log = await session.scalar(
        select(ExportLog).where(
            ExportLog.order_id == order.id,
            ExportLog.export_type == f"mappings_{payload.format}",
            ExportLog.checksum == checksum,
        )
    )
    if existing_log:
        return existing_log, body, raw_body
    mark_codes = await session.scalars(
        select(MarkCode)
        .join(PackageUnit, PackageUnit.id == MarkCode.package_unit_id)
        .where(PackageUnit.order_id == order.id, MarkCode.status == "packed")
    )
    for mark_code in mark_codes:
        mark_code.status = "exported"
        mark_code.exported_at = utcnow()
    export_log = ExportLog(
        plant_id=order.plant_id,
        order_id=order.id,
        requested_by=identity.user_id,
        export_type=f"mappings_{payload.format}",
        parameters_json=payload.model_dump(),
        row_count=len(rows),
        checksum=checksum,
    )
    session.add(export_log)
    await session.flush()
    await audit_sink.record(
        session,
        organization_id=order.plant_id,
        actor_user_id=identity.user_id,
        action="export.generated",
        object_type="export_log",
        object_id=export_log.id,
        payload={"row_count": len(rows), "checksum": checksum},
    )
    await session.commit()
    return export_log, body, raw_body


async def list_order_exports(
    session: AsyncSession,
    *,
    identity: Identity,
    order_id: UUID,
    limit: int = 20,
    offset: int = 0,
) -> list[ExportLog]:
    order = await get_order(session, identity=identity, order_id=order_id)
    return list(
        await session.scalars(
            select(ExportLog)
            .where(ExportLog.order_id == order.id)
            .order_by(ExportLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    )
