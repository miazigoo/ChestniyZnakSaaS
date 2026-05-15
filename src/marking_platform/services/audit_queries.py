from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity
from marking_platform.errors import AppError
from marking_platform.models import AuditLog
from marking_platform.permissions import ensure_role


async def list_audit_logs(
    session: AsyncSession,
    *,
    identity: Identity,
    action: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[AuditLog]:
    ensure_role(identity.role, {"plant_owner", "plant_manager", "supplier_admin"})
    stmt = select(AuditLog)
    if identity.role != "platform_super_admin":
        stmt = stmt.where(AuditLog.organization_id == identity.org_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if date_from:
        stmt = stmt.where(AuditLog.created_at >= date_from)
    if date_to:
        stmt = stmt.where(AuditLog.created_at <= date_to)
    result = await session.scalars(
        stmt.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
    )
    return list(result)


async def get_audit_log(session: AsyncSession, *, identity: Identity, log_id: UUID) -> AuditLog:
    ensure_role(identity.role, {"plant_owner", "plant_manager", "supplier_admin"})
    log = await session.get(AuditLog, log_id)
    if log is None:
        raise AppError("audit_log_not_found", "Audit log not found", 404)
    if identity.role != "platform_super_admin" and log.organization_id != identity.org_id:
        raise AppError("audit_log_not_found", "Audit log not found", 404)
    return log
