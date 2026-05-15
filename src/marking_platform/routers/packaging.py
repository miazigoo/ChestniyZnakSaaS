from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.database import get_session
from marking_platform.schemas.common import DataResponse, PaginationParams, pagination_meta
from marking_platform.schemas.packaging import (
    AttachParentRequest,
    OpenPackageRequest,
    ReopenPackageRequest,
    ScanBatchRequest,
    ScanCodeRequest,
)
from marking_platform.serializers import MARK_CODE_PUBLIC_FIELDS, PACKAGE_FIELDS, model_to_dict
from marking_platform.services import packaging as packaging_service

router = APIRouter(tags=["packaging"])


@router.get("/package-units", response_model=DataResponse)
async def list_packages(
    order_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    packages = await packaging_service.list_packages(
        session,
        identity=identity,
        order_id=order_id,
        status_filter=status_filter,
        limit=pagination.per_page,
        offset=pagination.offset,
    )
    return {
        "data": [model_to_dict(package, PACKAGE_FIELDS) for package in packages],
        "meta": pagination_meta(pagination, len(packages)),
    }


@router.post(
    "/package-units/open", response_model=DataResponse, status_code=status.HTTP_201_CREATED
)
async def open_package(
    payload: OpenPackageRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    package = await packaging_service.open_package(session, identity=identity, payload=payload)
    return {"data": model_to_dict(package, PACKAGE_FIELDS)}


@router.get("/package-units/{package_id}", response_model=DataResponse)
async def get_package(
    package_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    package = await packaging_service.get_package(session, identity=identity, package_id=package_id)
    return {"data": model_to_dict(package, PACKAGE_FIELDS)}


@router.get("/package-units/{package_id}/items", response_model=DataResponse)
async def list_package_items(
    package_id: UUID,
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    items = await packaging_service.list_package_items(
        session,
        identity=identity,
        package_id=package_id,
        limit=pagination.per_page,
        offset=pagination.offset,
    )
    return {
        "data": [model_to_dict(item, MARK_CODE_PUBLIC_FIELDS) for item in items],
        "meta": pagination_meta(pagination, len(items)),
    }


@router.post("/package-units/{package_id}/scan", response_model=DataResponse)
async def scan_code(
    package_id: UUID,
    payload: ScanCodeRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    result = await packaging_service.scan_code(
        session,
        identity=identity,
        package_id=package_id,
        mark_code=payload.mark_code,
        idempotency_key=idempotency_key,
    )
    return {"data": result}


@router.post("/package-units/{package_id}/scan-batch", response_model=DataResponse)
async def scan_batch(
    package_id: UUID,
    payload: ScanBatchRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    result = await packaging_service.scan_batch(
        session,
        identity=identity,
        package_id=package_id,
        events=payload.events,
    )
    return {"data": result}


@router.post("/package-units/{package_id}/close", response_model=DataResponse)
async def close_package(
    package_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    package = await packaging_service.close_package(
        session, identity=identity, package_id=package_id
    )
    return {"data": model_to_dict(package, PACKAGE_FIELDS)}


@router.post("/package-units/{package_id}/reopen", response_model=DataResponse)
async def reopen_package(
    package_id: UUID,
    payload: ReopenPackageRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    package = await packaging_service.reopen_package(
        session,
        identity=identity,
        package_id=package_id,
        reason=payload.reason,
    )
    return {"data": model_to_dict(package, PACKAGE_FIELDS)}


@router.post("/package-units/{package_id}/attach-parent", response_model=DataResponse)
async def attach_parent(
    package_id: UUID,
    payload: AttachParentRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    package = await packaging_service.attach_parent(
        session,
        identity=identity,
        package_id=package_id,
        parent_package_id=payload.parent_package_id,
    )
    return {"data": model_to_dict(package, PACKAGE_FIELDS)}
