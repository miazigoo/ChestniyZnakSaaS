from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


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


class PackagingRuleUpdateRequest(BaseModel):
    package_type: str | None = None
    capacity: int | None = Field(default=None, gt=0)
    allow_partial_fill: bool | None = None
    parent_package_type: str | None = None
    code_type: str | None = None
    notes: str | None = None
    is_active: bool | None = None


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
