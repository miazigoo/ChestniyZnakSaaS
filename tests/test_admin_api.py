from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.models import Organization, OrganizationUser, Subscription, User
from marking_platform.permissions import scopes_for_role
from marking_platform.security import create_access_token, hash_secret, utcnow
from tests.conftest import auth_headers
from tests.test_api_flow import _login, _register


async def _create_platform_admin(db_session: AsyncSession) -> str:
    organization = Organization(type="platform", name="Platform Admins")
    user = User(
        login="platform-admin",
        email="platform-admin@example.test",
        password_hash=hash_secret("secure-pass"),
        email_verified=True,
    )
    db_session.add_all([organization, user])
    await db_session.flush()
    db_session.add(
        OrganizationUser(
            organization_id=organization.id,
            user_id=user.id,
            role="platform_super_admin",
        )
    )
    await db_session.commit()
    return create_access_token(
        user_id=user.id,
        org_id=organization.id,
        org_type=organization.type,
        role="platform_super_admin",
        scopes=scopes_for_role("platform_super_admin"),
    )


@pytest.mark.asyncio
async def test_admin_organizations_are_superadmin_only(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    registered = await _register(client, "/api/v1/auth/register-plant", "admin-plant", "Plant")
    plant_token = await _login(client, "admin-plant")
    forbidden = await client.get("/api/v1/admin/organizations", headers=auth_headers(plant_token))
    assert forbidden.status_code == 403

    admin_token = await _create_platform_admin(db_session)
    listed = await client.get(
        "/api/v1/admin/organizations?type=plant", headers=auth_headers(admin_token)
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["data"][0]["id"] == registered["organization"]["id"]

    suspended = await client.post(
        f"/api/v1/admin/organizations/{registered['organization']['id']}/suspend",
        headers=auth_headers(admin_token),
    )
    assert suspended.status_code == 200, suspended.text
    assert suspended.json()["data"]["status"] == "suspended"


@pytest.mark.asyncio
async def test_admin_subscription_activation_and_stats(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    registered = await _register(
        client, "/api/v1/auth/register-plant", "admin-billing-plant", "Billing Plant"
    )
    subscription = await db_session.scalar(
        select(Subscription).where(Subscription.plant_id == UUID(registered["organization"]["id"]))
    )
    assert subscription is not None
    subscription.status = "past_due"
    subscription.expires_at = utcnow() - timedelta(days=1)
    await db_session.commit()

    admin_token = await _create_platform_admin(db_session)
    activated = await client.post(
        f"/api/v1/admin/subscriptions/{subscription.id}/activate",
        headers=auth_headers(admin_token),
        json={"days": 45, "reason": "manual test"},
    )
    assert activated.status_code == 200, activated.text
    assert activated.json()["data"]["status"] == "active"
    assert activated.json()["data"]["expires_at"] is not None

    stats = await client.get("/api/v1/admin/stats", headers=auth_headers(admin_token))
    assert stats.status_code == 200, stats.text
    assert stats.json()["data"]["plants_total"] == 1
    assert stats.json()["data"]["active_subscriptions"] == 1
