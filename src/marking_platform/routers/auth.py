from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from marking_platform.auth_context import get_current_user
from marking_platform.database import get_session
from marking_platform.permissions import ensure_role
from marking_platform.schemas import (
    DataResponse,
    LoginRequest,
    RefreshRequest,
    RegisterOrganizationRequest,
    UserCreateRequest,
)
from marking_platform.serializers import ORG_FIELDS, USER_FIELDS, model_to_dict
from marking_platform.services import auth as auth_service

router = APIRouter(tags=["auth"])


@router.post(
    "/auth/register-plant", response_model=DataResponse, status_code=status.HTTP_201_CREATED
)
def register_plant(
    payload: RegisterOrganizationRequest,
    session: Session = Depends(get_session),
) -> dict:
    organization, user = auth_service.register_organization(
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
def register_supplier(
    payload: RegisterOrganizationRequest,
    session: Session = Depends(get_session),
) -> dict:
    organization, user = auth_service.register_organization(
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
def login(payload: LoginRequest, session: Session = Depends(get_session)) -> dict:
    return {
        "data": auth_service.login(session, login_name=payload.login, password=payload.password)
    }


@router.post("/auth/refresh", response_model=DataResponse)
def refresh(payload: RefreshRequest, session: Session = Depends(get_session)) -> dict:
    return {"data": auth_service.refresh(session, refresh_token=payload.refresh_token)}


@router.get("/me", response_model=DataResponse)
def me(current: tuple = Depends(get_current_user)) -> dict:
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
def create_user(
    payload: UserCreateRequest,
    current: tuple = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    identity, _, _ = current
    ensure_role(identity.role, {"plant_owner", "supplier_admin"})
    user = auth_service.create_user(
        session,
        organization_id=identity.org_id,
        login_name=payload.login,
        password=payload.password,
        email=payload.email,
        role=payload.role,
        actor_user_id=identity.user_id,
    )
    return {"data": model_to_dict(user, USER_FIELDS)}
