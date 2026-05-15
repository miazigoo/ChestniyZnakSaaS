from pydantic import BaseModel, Field


class AdminSubscriptionActionRequest(BaseModel):
    days: int = Field(default=30, ge=1, le=366)
    reason: str | None = Field(default=None, max_length=500)
