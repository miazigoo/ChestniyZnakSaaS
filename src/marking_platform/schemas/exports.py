from pydantic import BaseModel, Field


class ExportRequest(BaseModel):
    format: str = "csv"
    delimiter: str = ";"
    encoding: str = "utf-8"
    include_header: bool = False
    columns: list[str] = Field(default_factory=lambda: ["mark_code", "package_code"])
