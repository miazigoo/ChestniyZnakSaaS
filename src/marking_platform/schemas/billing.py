from typing import Any

from pydantic import BaseModel


class BillingCheckoutRequest(BaseModel):
    plan_code: str = "starter_monthly"
    return_url: str | None = None


class BillingChangePlanRequest(BaseModel):
    plan_code: str


class BillingPlanResponse(BaseModel):
    code: str
    name: str
    amount_value: str
    currency: str
    period_days: int
    description: str
    trial_days: int = 14
    limits: dict[str, int | None] = {}
    features: list[str] = []


class YooKassaWebhookRequest(BaseModel):
    type: str | None = None
    event: str
    object: dict[str, Any]
