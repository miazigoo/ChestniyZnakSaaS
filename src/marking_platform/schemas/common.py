from typing import Any

from pydantic import BaseModel, Field


class DataResponse(BaseModel):
    data: Any
    meta: dict[str, Any] = Field(default_factory=dict)


class PaginationParams(BaseModel):
    page: int = Field(default=1, ge=1)
    per_page: int = Field(default=20, ge=1, le=100)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.per_page


def pagination_meta(pagination: PaginationParams, count: int) -> dict[str, int]:
    return {"page": pagination.page, "per_page": pagination.per_page, "count": count}
