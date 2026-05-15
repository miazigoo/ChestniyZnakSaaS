from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.database import get_session
from marking_platform.schemas.common import DataResponse, PaginationParams, pagination_meta
from marking_platform.schemas.devices import (
    DeviceActivateRequest,
    DeviceActivationCodeCreateRequest,
    DeviceUpdateRequest,
)
from marking_platform.serializers import DEVICE_FIELDS, model_to_dict
from marking_platform.services import devices as device_service

router = APIRouter(tags=["devices"])


@router.post("/devices/activation-codes", response_model=DataResponse)
async def create_activation_code(
    payload: DeviceActivationCodeCreateRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    result = await device_service.create_activation_code(
        session,
        identity=identity,
        payload=payload,
    )
    return {"data": result}


@router.post("/devices/activate", response_model=DataResponse)
async def activate_device(
    payload: DeviceActivateRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    result = await device_service.activate_device(session, payload=payload)
    return {"data": result}


@router.get("/devices", response_model=DataResponse)
async def list_devices(
    status_filter: str | None = Query(default=None, alias="status"),
    identity: Identity = Depends(get_current_identity),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    devices = await device_service.list_devices(
        session,
        identity=identity,
        status_filter=status_filter,
        limit=pagination.per_page,
        offset=pagination.offset,
    )
    return {
        "data": [model_to_dict(device, DEVICE_FIELDS) for device in devices],
        "meta": pagination_meta(pagination, len(devices)),
    }


@router.get("/devices/{device_id}", response_model=DataResponse)
async def get_device(
    device_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    device = await device_service.get_device(session, identity=identity, device_id=device_id)
    return {"data": model_to_dict(device, DEVICE_FIELDS)}


@router.patch("/devices/{device_id}", response_model=DataResponse)
async def update_device(
    device_id: UUID,
    payload: DeviceUpdateRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    device = await device_service.update_device(
        session,
        identity=identity,
        device_id=device_id,
        payload=payload,
    )
    return {"data": model_to_dict(device, DEVICE_FIELDS)}


@router.post("/devices/{device_id}/revoke", response_model=DataResponse)
async def revoke_device(
    device_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    device = await device_service.revoke_device(session, identity=identity, device_id=device_id)
    return {"data": model_to_dict(device, DEVICE_FIELDS)}


@router.delete("/devices/{device_id}", response_model=DataResponse)
async def delete_device(
    device_id: UUID,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    device = await device_service.delete_device(session, identity=identity, device_id=device_id)
    return {"data": model_to_dict(device, DEVICE_FIELDS)}
