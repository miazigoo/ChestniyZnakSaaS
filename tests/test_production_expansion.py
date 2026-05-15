import io
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.models import Subscription
from tests.conftest import auth_headers
from tests.test_api_flow import _login, _register


@pytest.mark.asyncio
async def test_billing_plans_and_subscription_limits(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    plant = await _register(client, "/api/v1/auth/register-plant", "limits-owner", "Limits Plant")
    token = await _login(client, "limits-owner")
    subscription = await db_session.scalar(
        select(Subscription).where(Subscription.plant_id == UUID(plant["organization"]["id"]))
    )
    assert subscription is not None
    subscription.max_users = 1
    await db_session.commit()

    plans = await client.get("/api/v1/billing/plans", headers=auth_headers(token))
    assert plans.status_code == 200, plans.text
    assert [plan["code"] for plan in plans.json()["data"]] == [
        "starter_monthly",
        "professional_monthly",
        "enterprise_monthly",
    ]

    blocked = await client.post(
        "/api/v1/users",
        headers=auth_headers(token),
        json={"login": "blocked-user", "password": "secure-pass", "role": "plant_manager"},
    )
    assert blocked.status_code == 402
    assert blocked.json()["error"]["code"] == "subscription_limit_reached"


@pytest.mark.asyncio
async def test_organization_profile_and_export_settings(client: httpx.AsyncClient) -> None:
    await _register(client, "/api/v1/auth/register-plant", "org-owner", "Org Plant")
    token = await _login(client, "org-owner")

    updated = await client.patch(
        "/api/v1/organizations/me",
        headers=auth_headers(token),
        json={"inn": "1234567890", "phone": "+79990000000", "timezone": "Europe/Moscow"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["inn"] == "1234567890"

    settings = await client.put(
        "/api/v1/organizations/me/export-settings",
        headers=auth_headers(token),
        json={
            "delimiter": ",",
            "encoding": "cp1251",
            "include_header": True,
            "column_order": ["mark_code", "package_code"],
            "filename_template": "custom-{order_number}.csv",
        },
    )
    assert settings.status_code == 200, settings.text

    read_back = await client.get(
        "/api/v1/organizations/me/export-settings", headers=auth_headers(token)
    )
    assert read_back.status_code == 200, read_back.text
    assert read_back.json()["data"]["encoding"] == "cp1251"


@pytest.mark.asyncio
async def test_code_pool_upload_and_stats(client: httpx.AsyncClient) -> None:
    await _register(client, "/api/v1/auth/register-plant", "upload-owner", "Upload Plant")
    token = await _login(client, "upload-owner")
    product = await client.post(
        "/api/v1/products",
        headers=auth_headers(token),
        json={"sku": "UPLOAD-1", "name": "Upload product"},
    )
    assert product.status_code == 201, product.text

    upload = await client.post(
        "/api/v1/code-pools/upload",
        headers=auth_headers(token),
        data={"product_id": product.json()["data"]["id"]},
        files={"file": ("codes.txt", io.BytesIO("UP-1\nUP-2\nUP-2\n".encode()), "text/plain")},
    )
    assert upload.status_code == 202, upload.text
    pool_id = upload.json()["data"]["id"]
    assert upload.json()["data"]["total_count"] == 2

    stats = await client.get(f"/api/v1/code-pools/{pool_id}/stats", headers=auth_headers(token))
    assert stats.status_code == 200, stats.text
    assert stats.json()["data"]["free"] == 2
    assert stats.json()["data"]["total"] == 2


@pytest.mark.asyncio
async def test_users_api_update_profile_and_deactivate(client: httpx.AsyncClient) -> None:
    await _register(client, "/api/v1/auth/register-plant", "users-owner", "Users Plant")
    token = await _login(client, "users-owner")

    created = await client.post(
        "/api/v1/users",
        headers=auth_headers(token),
        json={
            "login": "managed-user",
            "email": "managed@example.test",
            "password": "secure-pass",
            "role": "plant_manager",
        },
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["data"]["id"]

    listed = await client.get("/api/v1/users", headers=auth_headers(token))
    assert listed.status_code == 200, listed.text
    assert any(user["login"] == "managed-user" for user in listed.json()["data"])

    updated = await client.patch(
        f"/api/v1/users/{user_id}",
        headers=auth_headers(token),
        json={"display_name": "Managed User", "role": "plant_operator"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["display_name"] == "Managed User"

    profile = await client.patch(
        "/api/v1/me/profile",
        headers=auth_headers(token),
        json={"display_name": "Owner Name", "phone": "+79991112233"},
    )
    assert profile.status_code == 200, profile.text
    assert profile.json()["data"]["display_name"] == "Owner Name"

    deleted = await client.delete(f"/api/v1/users/{user_id}", headers=auth_headers(token))
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"]["is_active"] is False
