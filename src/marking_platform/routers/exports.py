from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.database import get_session
from marking_platform.schemas.common import DataResponse, PaginationParams, pagination_meta
from marking_platform.schemas.exports import ExportRequest
from marking_platform.serializers import EXPORT_FIELDS, model_to_dict
from marking_platform.services import exports as export_service

router = APIRouter(tags=["exports"])


@router.post(
    "/orders/{order_id}/exports", response_model=DataResponse, status_code=status.HTTP_202_ACCEPTED
)
async def generate_export(
    order_id: UUID,
    payload: ExportRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    export_log, _, _ = await export_service.build_order_mapping_csv(
        session,
        identity=identity,
        order_id=order_id,
        payload=payload,
    )
    return {"data": model_to_dict(export_log, EXPORT_FIELDS)}


@router.post("/orders/{order_id}/exports/download")
async def download_generated_export(
    order_id: UUID,
    payload: ExportRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> Response:
    _, _, body = await export_service.build_order_mapping_csv(
        session,
        identity=identity,
        order_id=order_id,
        payload=payload,
    )
    return Response(
        content=body,
        media_type=f"text/csv; charset={payload.encoding}",
        headers={"Content-Disposition": f'attachment; filename="order-{order_id}-mappings.csv"'},
    )


@router.get("/orders/{order_id}/exports", response_model=DataResponse)
async def list_order_exports(
    order_id: UUID,
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    logs = await export_service.list_order_exports(
        session,
        identity=identity,
        order_id=order_id,
        limit=pagination.per_page,
        offset=pagination.offset,
    )
    return {
        "data": [model_to_dict(log, EXPORT_FIELDS) for log in logs],
        "meta": pagination_meta(pagination, len(logs)),
    }
