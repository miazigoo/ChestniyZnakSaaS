from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class OpenPackageRequest(BaseModel):
    order_id: UUID
    order_line_id: UUID | None = None
    package_type: str = "box"
    code_type: str = "sscc"
    code_value: str = Field(min_length=1, max_length=255)
    capacity_override: int | None = Field(default=None, gt=0)


class ScanCodeRequest(BaseModel):
    mark_code: str = Field(min_length=1)


class ScanBatchEvent(BaseModel):
    event_id: str
    mark_code: str
    scanned_at: datetime | None = None


class ScanBatchRequest(BaseModel):
    events: list[ScanBatchEvent] = Field(min_length=1)


class AttachParentRequest(BaseModel):
    parent_package_id: UUID


class ReopenPackageRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
