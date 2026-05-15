from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class RegisterOrganizationRequest(BaseModel):
    organization_name: str = Field(min_length=2, max_length=255)
    legal_name: str | None = None
    country_code: str | None = Field(default=None, max_length=2)
    owner_login: str = Field(min_length=3, max_length=128)
    owner_email: str | None = None
    password: str = Field(min_length=8)


class LoginRequest(BaseModel):
    login: str
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class VerifyEmailRequest(BaseModel):
    token: str


class PasswordResetRequest(BaseModel):
    email: str


class PasswordResetConfirmRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=8)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int
    user: dict[str, Any]
    context: dict[str, Any]


class MeResponse(BaseModel):
    user: dict[str, Any]
    organization: dict[str, Any]
    role: str
    scopes: list[str]


class UserCreateRequest(BaseModel):
    login: str = Field(min_length=3, max_length=128)
    email: str | None = None
    password: str = Field(min_length=8)
    role: str


class UserUpdateRequest(BaseModel):
    email: str | None = None
    phone: str | None = Field(default=None, max_length=32)
    display_name: str | None = Field(default=None, max_length=255)
    role: str | None = None
    status: str | None = None
    is_active: bool | None = None


class MeProfileUpdateRequest(BaseModel):
    email: str | None = None
    phone: str | None = Field(default=None, max_length=32)
    display_name: str | None = Field(default=None, max_length=255)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    login: str
    email: str | None
    is_active: bool
    created_at: datetime
