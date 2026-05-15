from pydantic import BaseModel, Field


class OrganizationUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=255)
    legal_name: str | None = None
    inn: str | None = Field(default=None, max_length=12)
    kpp: str | None = Field(default=None, max_length=9)
    address: str | None = None
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = None
    timezone: str | None = Field(default=None, max_length=64)
    country_code: str | None = Field(default=None, max_length=2)


class OrganizationExportSettings(BaseModel):
    delimiter: str = Field(default=";", pattern=r"^(;|,|\t)$")
    encoding: str = Field(default="utf-8", pattern=r"^(utf-8|cp1251)$")
    include_header: bool = False
    column_order: list[str] = Field(default_factory=lambda: ["mark_code", "package_code"])
    filename_template: str = "order-{order_number}-{date}.csv"
