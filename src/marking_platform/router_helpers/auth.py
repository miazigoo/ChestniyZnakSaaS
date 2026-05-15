import json
from typing import Any
from urllib.parse import parse_qs

from fastapi import Request, status

from marking_platform.errors import AppError

LOGIN_FIELDS = ("login", "username", "user", "email", "login_name")
PASSWORD_FIELDS = ("password", "pass", "pwd")


def _clean_form_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    if value is None:
        return None
    cleaned = str(value).strip(" \t\r\n\0")
    return cleaned or None


def _pick_field(data: dict[str, Any], names: tuple[str, ...]) -> str | None:
    lowered = {key.lower(): value for key, value in data.items()}
    for name in names:
        value = _clean_form_value(lowered.get(name))
        if value:
            return value
    return None


def _parse_raw_login_payload(raw: bytes) -> dict[str, Any]:
    text = raw.decode("utf-8", errors="ignore").strip(" \t\r\n\0")
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict):
        return parsed

    query_data = parse_qs(text, keep_blank_values=False)
    flattened = {key: values[0] for key, values in query_data.items() if values}
    if flattened:
        return flattened

    for separator in ("\t", "\r\n", "\n", ";", ",", "|", ":"):
        if separator in text:
            login, password = [part.strip(" \t\r\n\0") for part in text.split(separator, 1)]
            return {"login": login, "password": password}
    return {}


async def parse_login_payload(request: Request) -> tuple[str, str]:
    content_type = request.headers.get("content-type", "").lower()
    data: dict[str, Any]
    if "application/json" in content_type:
        try:
            parsed = await request.json()
        except json.JSONDecodeError:
            parsed = {}
        data = parsed if isinstance(parsed, dict) else {}
    elif (
        "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type
    ):
        form = await request.form()
        data = dict(form)
    else:
        data = _parse_raw_login_payload(await request.body())

    if request.query_params:
        data = {**dict(request.query_params), **data}

    login = _pick_field(data, LOGIN_FIELDS)
    password = _pick_field(data, PASSWORD_FIELDS)
    if not login or not password:
        raise AppError(
            "missing_credentials",
            "Login and password are required",
            status.HTTP_400_BAD_REQUEST,
            {"received_fields": sorted(data.keys())},
        )
    return login, password
