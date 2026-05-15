from uuid import UUID

from pydantic import BaseModel, Field


class DeviceActivationCodeCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    user_id: UUID
    role: str = "supplier_tsd_user"


class DeviceActivateRequest(BaseModel):
    activation_code: str
    device_uid: str = Field(min_length=3, max_length=255)


class DeviceUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=255)
