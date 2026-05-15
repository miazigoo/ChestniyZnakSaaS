from fastapi import status

from marking_platform.errors import AppError

PLANT_WRITE_ROLES = {"plant_owner", "plant_manager", "plant_integration"}
PLANT_READ_ROLES = PLANT_WRITE_ROLES | {"plant_operator", "plant_viewer"}
SUPPLIER_ROLES = {"supplier_admin", "supplier_operator", "supplier_tsd_user"}
PACKAGING_ROLES = PLANT_WRITE_ROLES | {
    "plant_operator",
    "supplier_admin",
    "supplier_operator",
    "supplier_tsd_user",
}

ROLE_SCOPES: dict[str, list[str]] = {
    "platform_super_admin": ["*"],
    "plant_owner": [
        "org:read",
        "org:write",
        "users:read",
        "users:write",
        "partners:read",
        "partners:write",
        "products:read",
        "products:write",
        "packaging_rules:read",
        "packaging_rules:write",
        "orders:read",
        "orders:write",
        "codes:read",
        "codes:write",
        "codes:download",
        "packages:read",
        "packages:write",
        "exports:read",
        "exports:write",
        "audit:read",
        "billing:read",
        "billing:write",
    ],
    "plant_manager": [
        "org:read",
        "partners:read",
        "partners:write",
        "products:read",
        "products:write",
        "packaging_rules:read",
        "packaging_rules:write",
        "orders:read",
        "orders:write",
        "codes:read",
        "codes:write",
        "codes:download",
        "packages:read",
        "packages:write",
        "exports:read",
        "exports:write",
        "audit:read",
        "billing:read",
    ],
    "plant_operator": ["orders:read", "packages:read", "packages:write", "exports:read"],
    "plant_viewer": ["orders:read", "packages:read", "exports:read"],
    "plant_integration": [
        "orders:read",
        "orders:write",
        "codes:import",
        "codes:download",
        "exports:generate",
        "exports:download",
    ],
    "supplier_admin": [
        "org:read",
        "users:read",
        "users:write",
        "partners:read",
        "orders:assigned:read",
        "codes:download",
        "packages:read",
        "packages:write",
        "audit:read",
    ],
    "supplier_operator": [
        "orders:assigned:read",
        "codes:download",
        "packages:read",
        "packages:write",
    ],
    "supplier_tsd_user": [
        "orders:assigned:read",
        "packages:open",
        "packages:scan",
        "packages:close",
        "packages:attach_parent",
    ],
}


def scopes_for_role(role: str) -> list[str]:
    return ROLE_SCOPES.get(role, [])


def ensure_role(role: str, allowed: set[str]) -> None:
    if role not in allowed and role != "platform_super_admin":
        raise AppError("forbidden", "Access denied", status.HTTP_403_FORBIDDEN)


def ensure_scope(scopes: list[str], required: str) -> None:
    if "*" not in scopes and required not in scopes:
        raise AppError("forbidden", "Scope is not allowed", status.HTTP_403_FORBIDDEN)
