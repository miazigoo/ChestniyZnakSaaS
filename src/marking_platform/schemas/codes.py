from uuid import UUID

from pydantic import BaseModel, Field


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
