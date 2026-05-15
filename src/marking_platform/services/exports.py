import csv
import io
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from marking_platform.auth_context import Identity
from marking_platform.models import ExportLog, MarkCode, PackageUnit
from marking_platform.schemas import ExportRequest
from marking_platform.security import sha256_text, utcnow
from marking_platform.services.audit import audit_sink
from marking_platform.services.billing import ensure_subscription_active
from marking_platform.services.core import get_order


def build_order_mapping_csv(
    session: Session,
    *,
    identity: Identity,
    order_id: UUID,
    payload: ExportRequest,
) -> tuple[ExportLog, str]:
    order = get_order(session, identity=identity, order_id=order_id)
    ensure_subscription_active(session, plant_id=order.plant_id)
    rows = list(
        session.execute(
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
    checksum = sha256_text(body)
    for mark_code in session.scalars(
        select(MarkCode)
        .join(PackageUnit, PackageUnit.id == MarkCode.package_unit_id)
        .where(PackageUnit.order_id == order.id)
    ):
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
    audit_sink.record(
        session,
        organization_id=order.plant_id,
        actor_user_id=identity.user_id,
        action="export.generated",
        object_type="export_log",
        object_id=export_log.id,
        payload={"row_count": len(rows), "checksum": checksum},
    )
    session.commit()
    return export_log, body


def list_order_exports(session: Session, *, identity: Identity, order_id: UUID) -> list[ExportLog]:
    order = get_order(session, identity=identity, order_id=order_id)
    return list(
        session.scalars(
            select(ExportLog)
            .where(ExportLog.order_id == order.id)
            .order_by(ExportLog.created_at.desc())
        )
    )
