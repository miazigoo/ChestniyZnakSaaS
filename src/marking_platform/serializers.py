from collections.abc import Iterable
from datetime import date, datetime
from typing import Any
from uuid import UUID


def value_to_json(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def model_to_dict(model: object, fields: Iterable[str]) -> dict[str, Any]:
    return {field: value_to_json(getattr(model, field)) for field in fields}


ORG_FIELDS = ["id", "type", "name", "legal_name", "country_code", "timezone", "status"]
USER_FIELDS = ["id", "login", "email", "is_active", "created_at"]
PARTNER_FIELDS = ["id", "plant_id", "supplier_id", "status", "invited_at", "accepted_at"]
PRODUCT_FIELDS = ["id", "plant_id", "sku", "name", "gtin", "unit", "status"]
RULE_FIELDS = [
    "id",
    "plant_id",
    "product_id",
    "package_type",
    "capacity",
    "allow_partial_fill",
    "parent_package_type",
    "code_type",
    "is_active",
]
ORDER_FIELDS = [
    "id",
    "plant_id",
    "supplier_id",
    "order_number",
    "external_number",
    "status",
    "planned_date",
    "deadline_at",
]
ORDER_LINE_FIELDS = [
    "id",
    "order_id",
    "product_id",
    "quantity",
    "required_code_quantity",
    "packaging_rule_id",
    "status",
]
POOL_FIELDS = [
    "id",
    "plant_id",
    "product_id",
    "source",
    "status",
    "total_count",
    "original_filename",
]
PACKAGE_FIELDS = [
    "id",
    "plant_id",
    "order_id",
    "order_line_id",
    "package_type",
    "code_type",
    "code_value",
    "parent_id",
    "capacity",
    "current_count",
    "status",
    "opened_at",
    "closed_at",
]
EXPORT_FIELDS = ["id", "plant_id", "order_id", "export_type", "row_count", "checksum", "created_at"]
BILLING_SUBSCRIPTION_FIELDS = [
    "id",
    "plant_id",
    "plan_code",
    "status",
    "amount_value",
    "currency",
    "period_days",
    "auto_renew",
    "started_at",
    "expires_at",
    "next_charge_at",
    "canceled_at",
]
BILLING_PAYMENT_FIELDS = [
    "id",
    "subscription_id",
    "plant_id",
    "provider",
    "provider_payment_id",
    "kind",
    "status",
    "amount_value",
    "currency",
    "confirmation_url",
    "paid",
    "test",
    "created_at",
]


def order_to_dict(order: object) -> dict[str, Any]:
    data = model_to_dict(order, ORDER_FIELDS)
    data["lines"] = [model_to_dict(line, ORDER_LINE_FIELDS) for line in getattr(order, "lines", [])]
    return data
