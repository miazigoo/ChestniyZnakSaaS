from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity, get_current_identity
from marking_platform.database import get_session
from marking_platform.schemas.common import DataResponse
from marking_platform.schemas.organizations import (
    OrganizationExportSettings,
    OrganizationUpdateRequest,
)
from marking_platform.serializers import ORG_FIELDS, model_to_dict
from marking_platform.services import organizations as organization_service

router = APIRouter(tags=["organizations"])


@router.get("/organizations/me", response_model=DataResponse)
async def get_my_organization(
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    organization = await organization_service.get_current_organization(session, identity=identity)
    return {"data": model_to_dict(organization, ORG_FIELDS)}


@router.patch("/organizations/me", response_model=DataResponse)
async def update_my_organization(
    payload: OrganizationUpdateRequest,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    organization = await organization_service.update_current_organization(
        session,
        identity=identity,
        payload=payload,
    )
    return {"data": model_to_dict(organization, ORG_FIELDS)}


@router.get("/organizations/me/export-settings", response_model=DataResponse)
async def get_export_settings(
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    settings = await organization_service.get_export_settings(session, identity=identity)
    return {"data": settings.model_dump()}


@router.put("/organizations/me/export-settings", response_model=DataResponse)
async def update_export_settings(
    payload: OrganizationExportSettings,
    identity: Identity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> dict:
    settings = await organization_service.update_export_settings(
        session,
        identity=identity,
        payload=payload,
    )
    return {"data": settings.model_dump()}
