from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.database import get_session
from marking_platform.schemas.common import DataResponse, PaginationParams, pagination_meta
from marking_platform.serializers import AUDIT_LOG_FIELDS, model_to_dict
from marking_platform.services import audit_queries

router = APIRouter(tags=["audit"])


@router.get("/audit/logs", response_model=DataResponse)
async def list_audit_logs(
    action: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None, alias="from"),
    date_to: datetime | None = Query(default=None, alias="to"),
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    logs = await audit_queries.list_audit_logs(
        session,
        identity=identity,
        action=action,
        date_from=date_from,
        date_to=date_to,
        limit=pagination.per_page,
        offset=pagination.offset,
    )
    return {
        "data": [model_to_dict(log, AUDIT_LOG_FIELDS) for log in logs],
        "meta": pagination_meta(pagination, len(logs)),
    }


@router.get("/audit/logs/{log_id}", response_model=DataResponse)
async def get_audit_log(
    log_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    log = await audit_queries.get_audit_log(session, identity=identity, log_id=log_id)
    return {"data": model_to_dict(log, AUDIT_LOG_FIELDS)}
