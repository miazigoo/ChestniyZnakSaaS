import re
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marking_platform.models import EmailNotification, User
from tests.test_api_flow import _register


def _token_from_body(body: str) -> str:
    match = re.search(r"token=([^\"<>]+)", body)
    assert match is not None
    return match.group(1)


@pytest.mark.asyncio
async def test_email_verification_token_is_hashed_and_notification_is_queued(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    registered = await _register(
        client, "/api/v1/auth/register-plant", "verify-owner", "Verify Plant"
    )
    user_id = registered["user"]["id"]
    user = await db_session.scalar(select(User).where(User.id == UUID(user_id)))
    assert user is not None
    assert user.email_verified is False
    assert user.email_verification_token is not None

    notification = await db_session.scalar(
        select(EmailNotification).where(
            EmailNotification.user_id == user.id,
            EmailNotification.kind == "email_verification",
        )
    )
    assert notification is not None
    assert notification.status == "pending"
    token = _token_from_body(notification.body_html or "")
    assert token != user.email_verification_token

    verified = await client.post("/api/v1/auth/verify-email", json={"token": token})
    assert verified.status_code == 200, verified.text
    assert verified.json()["data"]["email_verified"] is True


@pytest.mark.asyncio
async def test_password_reset_hashes_token_and_revokes_refresh_token(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    await _register(client, "/api/v1/auth/register-plant", "reset-owner", "Reset Plant")
    login = await client.post(
        "/api/v1/auth/login",
        json={"login": "reset-owner", "password": "secure-pass"},
    )
    assert login.status_code == 200, login.text
    old_refresh = login.json()["data"]["refresh_token"]

    requested = await client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "reset-owner@example.test"},
    )
    assert requested.status_code == 200, requested.text
    notification = await db_session.scalar(
        select(EmailNotification)
        .where(EmailNotification.recipient_email == "reset-owner@example.test")
        .where(EmailNotification.kind == "password_reset")
        .order_by(EmailNotification.created_at.desc())
    )
    assert notification is not None
    token = _token_from_body(notification.body_html or "")
    user = await db_session.scalar(select(User).where(User.login == "reset-owner"))
    assert user is not None
    assert token != user.password_reset_token_hash

    confirmed = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": "new-secure-pass"},
    )
    assert confirmed.status_code == 200, confirmed.text

    old_refresh_response = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": old_refresh},
    )
    assert old_refresh_response.status_code == 401

    new_login = await client.post(
        "/api/v1/auth/login",
        json={"login": "reset-owner", "password": "new-secure-pass"},
    )
    assert new_login.status_code == 200, new_login.text
