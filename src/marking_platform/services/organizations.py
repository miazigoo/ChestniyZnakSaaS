from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import Identity
from marking_platform.errors import AppError
from marking_platform.models import Organization
from marking_platform.permissions import ensure_role
from marking_platform.schemas.organizations import (
    OrganizationExportSettings,
    OrganizationUpdateRequest,
)
from marking_platform.services.audit import audit_sink


async def get_current_organization(session: AsyncSession, *, identity: Identity) -> Organization:
    organization = await session.get(Organization, identity.org_id)
    if organization is None or organization.deleted_at is not None:
        raise AppError("organization_not_found", "Organization not found", 404)
    return organization


async def update_current_organization(
    session: AsyncSession,
    *,
    identity: Identity,
    payload: OrganizationUpdateRequest,
) -> Organization:
    ensure_role(identity.role, {"plant_owner", "plant_manager", "supplier_admin"})
    organization = await get_current_organization(session, identity=identity)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(organization, key, value)
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="organization.updated",
        object_type="organization",
        object_id=organization.id,
    )
    await session.commit()
    return organization


async def get_export_settings(
    session: AsyncSession, *, identity: Identity
) -> OrganizationExportSettings:
    organization = await get_current_organization(session, identity=identity)
    settings = (organization.settings_json or {}).get("export", {})
    return OrganizationExportSettings(**settings)


async def update_export_settings(
    session: AsyncSession,
    *,
    identity: Identity,
    payload: OrganizationExportSettings,
) -> OrganizationExportSettings:
    ensure_role(identity.role, {"plant_owner", "plant_manager", "plant_integration"})
    organization = await get_current_organization(session, identity=identity)
    settings = dict(organization.settings_json or {})
    settings["export"] = payload.model_dump()
    organization.settings_json = settings
    await audit_sink.record(
        session,
        organization_id=identity.org_id,
        actor_user_id=identity.user_id,
        action="organization.export_settings_updated",
        object_type="organization",
        object_id=organization.id,
        payload=payload.model_dump(),
    )
    await session.commit()
    return payload
