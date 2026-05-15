import httpx
import pytest

from tests.test_api_flow import _register


@pytest.mark.asyncio
async def test_login_accepts_scanner_friendly_payloads(client: httpx.AsyncClient) -> None:
    await _register(client, "/api/v1/auth/register-plant", "scanner-owner", "Scanner Plant")

    form_response = await client.post(
        "/api/v1/auth/login",
        data={"username": "scanner-owner\r\n", "password": "secure-pass\n"},
    )
    assert form_response.status_code == 200, form_response.text

    email_alias_response = await client.post(
        "/api/v1/auth/login",
        json={"email": "scanner-owner@example.test", "pass": "secure-pass"},
    )
    assert email_alias_response.status_code == 200, email_alias_response.text

    raw_response = await client.post(
        "/api/v1/auth/login",
        content="scanner-owner\tsecure-pass\r\n",
        headers={"content-type": "text/plain"},
    )
    assert raw_response.status_code == 200, raw_response.text


@pytest.mark.asyncio
async def test_login_returns_clear_error_when_payload_is_empty(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post("/api/v1/auth/login", json={})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "missing_credentials"
    assert response.json()["error"]["details"]["received_fields"] == []
