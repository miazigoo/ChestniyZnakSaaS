import base64
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import jwt

from marking_platform.config import Settings, get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def hash_secret(secret: str, salt: bytes | None = None) -> str:
    actual_salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), actual_salt, 200_000)
    return (
        base64.urlsafe_b64encode(actual_salt).decode("ascii")
        + "$"
        + base64.urlsafe_b64encode(digest).decode("ascii")
    )


def verify_secret(secret: str, encoded: str) -> bool:
    salt_raw, digest_raw = encoded.split("$", 1)
    salt = base64.urlsafe_b64decode(salt_raw.encode("ascii"))
    expected = base64.urlsafe_b64decode(digest_raw.encode("ascii"))
    actual = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, 200_000)
    return hmac.compare_digest(actual, expected)


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(48)


def create_access_token(
    *,
    user_id: UUID,
    org_id: UUID,
    org_type: str,
    role: str,
    scopes: list[str],
    device_id: UUID | None = None,
    settings: Settings | None = None,
) -> str:
    cfg = settings or get_settings()
    now = utcnow()
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "org_id": str(org_id),
        "org_type": org_type,
        "role": role,
        "scopes": scopes,
        "device_id": str(device_id) if device_id else None,
        "iss": cfg.jwt_issuer,
        "aud": cfg.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=cfg.access_token_ttl_min)).timestamp()),
    }
    return str(jwt.encode(payload, cfg.jwt_secret, algorithm="HS256"))


def decode_access_token(token: str, settings: Settings | None = None) -> dict[str, Any]:
    cfg = settings or get_settings()
    return jwt.decode(
        token,
        cfg.jwt_secret,
        algorithms=["HS256"],
        audience=cfg.jwt_audience,
        issuer=cfg.jwt_issuer,
    )
