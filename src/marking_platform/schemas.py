from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DataResponse(BaseModel):
    data: Any
    meta: dict[str, Any] = Field(default_factory=dict)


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


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    login: str
    email: str | None
    is_active: bool
    created_at: datetime


class PartnerInviteRequest(BaseModel):
    supplier_id: UUID | None = None
    supplier_name: str | None = None
    supplier_email: str | None = None


class ProductCreateRequest(BaseModel):
    sku: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    gtin: str | None = None
    unit: str = "pcs"
    attributes_json: dict[str, Any] | None = None


class ProductUpdateRequest(BaseModel):
    name: str | None = None
    gtin: str | None = None
    unit: str | None = None
    status: str | None = None
    attributes_json: dict[str, Any] | None = None


class PackagingRuleCreateRequest(BaseModel):
    product_id: UUID
    package_type: str = "box"
    capacity: int = Field(gt=0)
    allow_partial_fill: bool = True
    parent_package_type: str | None = None
    code_type: str = "sscc"
    notes: str | None = None


class OrderLineCreateRequest(BaseModel):
    product_id: UUID
    quantity: int = Field(gt=0)
    required_code_quantity: int = Field(gt=0)
    packaging_rule_id: UUID | None = None


class OrderCreateRequest(BaseModel):
    order_number: str = Field(min_length=1, max_length=128)
    supplier_id: UUID
    external_number: str | None = None
    planned_date: date | None = None
    deadline_at: datetime | None = None
    lines: list[OrderLineCreateRequest] = Field(min_length=1)


class OrderAssignSupplierRequest(BaseModel):
    supplier_id: UUID


class CodePoolImportRequest(BaseModel):
    product_id: UUID | None = None
    source: str = "api"
    original_filename: str | None = None
    codes: list[str] = Field(min_length=1)


class ReserveLineRequest(BaseModel):
    order_line_id: UUID
    pool_id: UUID | None = None
    quantity: int = Field(gt=0)


class ReserveCodesRequest(BaseModel):
    lines: list[ReserveLineRequest] = Field(min_length=1)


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


class ExportRequest(BaseModel):
    format: str = "csv"
    delimiter: str = ";"
    encoding: str = "utf-8"
    include_header: bool = False
    columns: list[str] = Field(default_factory=lambda: ["mark_code", "package_code"])


class BillingCheckoutRequest(BaseModel):
    plan_code: str = "starter_monthly"
    return_url: str | None = None


class BillingPlanResponse(BaseModel):
    code: str
    name: str
    amount_value: str
    currency: str
    period_days: int
    description: str


class YooKassaWebhookRequest(BaseModel):
    type: str | None = None
    event: str
    object: dict[str, Any]
