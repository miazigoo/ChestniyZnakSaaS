from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.models import Device
from tests.conftest import auth_headers
from tests.test_api_flow import _login, _register


@pytest.mark.asyncio
async def test_device_activation_crud_revoke_and_heartbeat(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    await _register(client, "/api/v1/auth/register-supplier", "device-admin", "Device Supplier")
    admin_token = await _login(client, "device-admin")
    user = await client.post(
        "/api/v1/users",
        headers=auth_headers(admin_token),
        json={
            "login": "device-user",
            "email": "device-user@example.test",
            "password": "secure-pass",
            "role": "supplier_operator",
        },
    )
    assert user.status_code == 201, user.text

    activation_code = await client.post(
        "/api/v1/devices/activation-codes",
        headers=auth_headers(admin_token),
        json={
            "name": "TSD-001",
            "user_id": user.json()["data"]["id"],
            "role": "supplier_tsd_user",
        },
    )
    assert activation_code.status_code == 200, activation_code.text
    raw_code = activation_code.json()["data"]["activation_code"]

    activated = await client.post(
        "/api/v1/devices/activate",
        json={"activation_code": raw_code, "device_uid": "android-device-001"},
    )
    assert activated.status_code == 200, activated.text
    device_id = activated.json()["data"]["device_id"]
    device_token = activated.json()["data"]["access_token"]
    assert activated.json()["data"]["role"] == "supplier_tsd_user"

    me = await client.get("/api/v1/me", headers=auth_headers(device_token))
    assert me.status_code == 200, me.text
    device = await db_session.scalar(select(Device).where(Device.id == UUID(device_id)))
    assert device is not None
    assert device.last_seen_at is not None

    devices = await client.get("/api/v1/devices", headers=auth_headers(admin_token))
    assert devices.status_code == 200, devices.text
    assert devices.json()["meta"]["count"] == 1

    updated = await client.patch(
        f"/api/v1/devices/{device_id}",
        headers=auth_headers(admin_token),
        json={"name": "TSD-001-renamed"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["name"] == "TSD-001-renamed"

    revoked = await client.post(
        f"/api/v1/devices/{device_id}/revoke",
        headers=auth_headers(admin_token),
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["data"]["status"] == "revoked"

    blocked = await client.get("/api/v1/me", headers=auth_headers(device_token))
    assert blocked.status_code == 401
    assert blocked.json()["error"]["code"] == "unauthorized"
