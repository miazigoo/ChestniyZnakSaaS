from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.auth_context import get_current_user
from marking_platform.database import get_session
from marking_platform.permissions import ensure_role
from marking_platform.router_helpers.auth import parse_login_payload
from marking_platform.schemas.auth import (
    ChangePasswordRequest,
    MeProfileUpdateRequest,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    RefreshRequest,
    RegisterOrganizationRequest,
    UserCreateRequest,
    UserUpdateRequest,
    VerifyEmailRequest,
)
from marking_platform.schemas.common import DataResponse, PaginationParams, pagination_meta
from marking_platform.serializers import ORG_FIELDS, USER_FIELDS, model_to_dict
from marking_platform.services import auth as auth_service

router = APIRouter(tags=["auth"])


def user_with_membership_to_dict(user: object, membership: object) -> dict:
    data = model_to_dict(user, USER_FIELDS)
    data["role"] = getattr(membership, "role")
    data["membership_status"] = getattr(membership, "status")
    return data


@router.post(
    "/auth/register-plant", response_model=DataResponse, status_code=status.HTTP_201_CREATED
)
async def register_plant(
    payload: RegisterOrganizationRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    organization, user = await auth_service.register_organization(
        session,
        organization_type="plant",
        organization_name=payload.organization_name,
        legal_name=payload.legal_name,
        country_code=payload.country_code,
        owner_login=payload.owner_login,
        owner_email=payload.owner_email,
        password=payload.password,
    )
    return {
        "data": {
            "organization": model_to_dict(organization, ORG_FIELDS),
            "user": model_to_dict(user, USER_FIELDS),
        }
    }


@router.post(
    "/auth/register-supplier", response_model=DataResponse, status_code=status.HTTP_201_CREATED
)
async def register_supplier(
    payload: RegisterOrganizationRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    organization, user = await auth_service.register_organization(
        session,
        organization_type="supplier",
        organization_name=payload.organization_name,
        legal_name=payload.legal_name,
        country_code=payload.country_code,
        owner_login=payload.owner_login,
        owner_email=payload.owner_email,
        password=payload.password,
    )
    return {
        "data": {
            "organization": model_to_dict(organization, ORG_FIELDS),
            "user": model_to_dict(user, USER_FIELDS),
        }
    }


@router.post("/auth/login", response_model=DataResponse)
async def login(request: Request, session: AsyncSession = Depends(get_session)) -> dict:
    login_name, password = await parse_login_payload(request)
    return {"data": await auth_service.login(session, login_name=login_name, password=password)}


@router.post("/auth/refresh", response_model=DataResponse)
async def refresh(payload: RefreshRequest, session: AsyncSession = Depends(get_session)) -> dict:
    return {"data": await auth_service.refresh(session, refresh_token=payload.refresh_token)}


@router.post("/auth/verify-email", response_model=DataResponse)
async def verify_email(
    payload: VerifyEmailRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    user = await auth_service.verify_email(session, token=payload.token)
    return {"data": model_to_dict(user, USER_FIELDS)}


@router.post("/auth/password-reset/request", response_model=DataResponse)
async def request_password_reset(
    payload: PasswordResetRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await auth_service.request_password_reset(session, email=payload.email)
    return {"data": {"status": "ok"}}


@router.post("/auth/password-reset/confirm", response_model=DataResponse)
async def confirm_password_reset(
    payload: PasswordResetConfirmRequest,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await auth_service.confirm_password_reset(
        session,
        token=payload.token,
        new_password=payload.new_password,
    )
    return {"data": {"status": "ok"}}


@router.get("/me", response_model=DataResponse)
async def me(current: tuple = Depends(get_current_user)) -> dict:
    identity, user, organization = current
    return {
        "data": {
            "user": model_to_dict(user, USER_FIELDS),
            "organization": model_to_dict(organization, ORG_FIELDS),
            "role": identity.role,
            "scopes": identity.scopes,
        }
    }


@router.post("/users", response_model=DataResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreateRequest,
    current: tuple = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    identity, _, _ = current
    ensure_role(identity.role, {"plant_owner", "supplier_admin"})
    user = await auth_service.create_user(
        session,
        organization_id=identity.org_id,
        login_name=payload.login,
        password=payload.password,
        email=payload.email,
        role=payload.role,
        actor_user_id=identity.user_id,
    )
    return {"data": model_to_dict(user, USER_FIELDS)}


@router.get("/users", response_model=DataResponse)
async def list_users(
    current: tuple = Depends(get_current_user),
    pagination: PaginationParams = Depends(),
    session: AsyncSession = Depends(get_session),
) -> dict:
    identity, _, _ = current
    ensure_role(identity.role, {"plant_owner", "plant_manager", "supplier_admin"})
    users = await auth_service.list_organization_users(
        session,
        identity_org_id=identity.org_id,
        limit=pagination.per_page,
        offset=pagination.offset,
    )
    return {
        "data": [user_with_membership_to_dict(user, membership) for user, membership in users],
        "meta": pagination_meta(pagination, len(users)),
    }


@router.get("/users/{user_id}", response_model=DataResponse)
async def get_user(
    user_id: UUID,
    current: tuple = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    identity, _, _ = current
    ensure_role(identity.role, {"plant_owner", "plant_manager", "supplier_admin"})
    user, membership = await auth_service.get_organization_user(
        session,
        organization_id=identity.org_id,
        user_id=user_id,
    )
    return {"data": user_with_membership_to_dict(user, membership)}


@router.patch("/users/{user_id}", response_model=DataResponse)
async def update_user(
    user_id: UUID,
    payload: UserUpdateRequest,
    current: tuple = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    identity, _, _ = current
    ensure_role(identity.role, {"plant_owner", "supplier_admin"})
    user = await auth_service.update_organization_user(
        session,
        organization_id=identity.org_id,
        user_id=user_id,
        actor_user_id=identity.user_id,
        payload=payload,
    )
    return {"data": model_to_dict(user, USER_FIELDS)}


@router.delete("/users/{user_id}", response_model=DataResponse)
async def deactivate_user(
    user_id: UUID,
    current: tuple = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    identity, _, _ = current
    ensure_role(identity.role, {"plant_owner", "supplier_admin"})
    user = await auth_service.deactivate_organization_user(
        session,
        organization_id=identity.org_id,
        user_id=user_id,
        actor_user_id=identity.user_id,
    )
    return {"data": model_to_dict(user, USER_FIELDS)}


@router.patch("/me/profile", response_model=DataResponse)
async def update_my_profile(
    payload: MeProfileUpdateRequest,
    current: tuple = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    identity, _, _ = current
    user = await auth_service.update_own_profile(
        session,
        user_id=identity.user_id,
        organization_id=identity.org_id,
        payload=payload,
    )
    return {"data": model_to_dict(user, USER_FIELDS)}


@router.post("/me/change-password", response_model=DataResponse)
async def change_my_password(
    payload: ChangePasswordRequest,
    current: tuple = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    identity, _, _ = current
    await auth_service.change_own_password(
        session,
        user_id=identity.user_id,
        organization_id=identity.org_id,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    return {"data": {"status": "ok"}}
