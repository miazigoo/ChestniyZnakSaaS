from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.config import get_settings
from marking_platform.database import get_session
from marking_platform.errors import AppError
from marking_platform.schemas.codes import CodePoolImportRequest, ReserveCodesRequest
from marking_platform.schemas.common import DataResponse, PaginationParams, pagination_meta
from marking_platform.serializers import POOL_FIELDS, model_to_dict
from marking_platform.services import codes as code_service

router = APIRouter(tags=["codes"])


@router.get("/code-pools", response_model=DataResponse)
async def list_code_pools(
    product_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    pagination: PaginationParams = Depends(),
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    pools = await code_service.list_code_pools(
        session,
        identity=identity,
        product_id=product_id,
        status_filter=status_filter,
        limit=pagination.per_page,
        offset=pagination.offset,
    )
    return {
        "data": [model_to_dict(pool, POOL_FIELDS) for pool in pools],
        "meta": pagination_meta(pagination, len(pools)),
    }


@router.get("/code-pools/{pool_id}", response_model=DataResponse)
async def get_code_pool(
    pool_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    pool = await code_service.get_code_pool(session, identity=identity, pool_id=pool_id)
    return {"data": model_to_dict(pool, POOL_FIELDS)}


@router.get("/code-pools/{pool_id}/stats", response_model=DataResponse)
async def get_code_pool_stats(
    pool_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    stats = await code_service.get_code_pool_stats(session, identity=identity, pool_id=pool_id)
    return {"data": stats}


@router.post(
    "/code-pools/import", response_model=DataResponse, status_code=status.HTTP_202_ACCEPTED
)
async def import_code_pool(
    payload: CodePoolImportRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    pool = await code_service.import_code_pool(session, identity=identity, payload=payload)
    return {"data": model_to_dict(pool, POOL_FIELDS)}


@router.post(
    "/code-pools/upload", response_model=DataResponse, status_code=status.HTTP_202_ACCEPTED
)
async def upload_code_pool(
    file: UploadFile = File(...),
    product_id: UUID | None = Form(default=None),
    source: str = Form(default="file_upload"),
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    content = await file.read()
    max_size = get_settings().code_upload_max_mb * 1024 * 1024
    if len(content) > max_size:
        raise AppError(
            "file_too_large",
            "File exceeds upload size limit",
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )
    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise AppError("unsupported_encoding", "File encoding is not supported")
    codes = [line.strip() for line in text.splitlines() if line.strip()]
    if not codes:
        raise AppError("empty_code_file", "Code file is empty")
    pool = await code_service.import_code_pool(
        session,
        identity=identity,
        payload=CodePoolImportRequest(
            product_id=product_id,
            source=source,
            original_filename=file.filename,
            codes=codes,
        ),
    )
    return {"data": model_to_dict(pool, POOL_FIELDS)}


@router.post("/orders/{order_id}/reserve-codes", response_model=DataResponse)
async def reserve_codes(
    order_id: UUID,
    payload: ReserveCodesRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    return {
        "data": await code_service.reserve_codes(
            session, identity=identity, order_id=order_id, payload=payload
        )
    }


@router.get("/orders/{order_id}/codes/download")
async def download_order_codes(
    order_id: UUID,
    delimiter: str = Query(default=";"),
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> Response:
    body = await code_service.download_order_codes(
        session,
        identity=identity,
        order_id=order_id,
        delimiter=delimiter,
    )
    return Response(
        content=body,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="order-{order_id}-codes.csv"'},
    )
