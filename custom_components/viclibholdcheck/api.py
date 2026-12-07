"""Tiny client for the Libraries Victoria (Solus) catalogue API."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
import json
import random
import re
from typing import Any

import aiohttp

from .const import (
    APP_BUILD,
    APP_PACKAGE,
    APP_VERSION,
    CHECK_SESSION_URL,
    CONF_ACCOUNTS,
    CONF_APP_ID,
    CONF_CARD_NUMBER,
    CONF_DEVICE_ID,
    CONF_DEVICE_SESSION,
    CONF_LOCALE,
    CONF_PIN,
    CONF_SESSION,
    CONF_TEMPLATE_ID,
    CONF_USER_ID,
    DEFAULT_LOCALE,
    DEVICE_INFO,
    HOLDS_URL,
    LOGIN_URL,
    LOGIN_USER_AGENT,
    ORIGIN,
    USER_AGENT,
    ZERO_GUID,
)

_DATE_RE = re.compile(r"/Date\((-?\d+)")
_TOKEN_RE = re.compile(r'("AuthToken"\s*:\s*")[^"]*(")', re.IGNORECASE)
# The service answers an unaccepted session with this (invalid JSON) stub.
_STUB_RE = re.compile(r"""^\{\s*['"]d['"]\s*:\s*\{\s*\}\s*\}$""")
_AUTH_HINTS = ("session", "login", "logged", "token", "auth", "expired")


class ApiError(Exception):
    """Generic API / connection problem."""


class AuthError(ApiError):
    """Credentials or session rejected."""


def _snippet(text: str, limit: int = 300) -> str:
    """Short, token-redacted preview of a response body for error messages."""
    text = _TOKEN_RE.sub(r"\1<redacted>\2", text)
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[:limit] + "..."
    return repr(text)


def _parse_ms_date(value: str | None) -> datetime | None:
    """Parse ASP.NET '/Date(1797166800000)/' into an aware datetime."""
    if not value:
        return None
    match = _DATE_RE.search(value)
    if not match:
        return None
    return datetime.fromtimestamp(int(match.group(1)) / 1000, tz=UTC)


def _account_name(user: Mapping[str, Any]) -> str:
    name = str(user.get("FirstName") or user.get("UserName") or user.get("UserID"))
    name = name.strip()
    return name.capitalize() if name.islower() else name


def _accounts_from(
    users: list[dict[str, Any]], user_id: str
) -> list[dict[str, str]]:
    """The logged-in account first, then every other account in the list."""
    main = next((u for u in users if str(u.get("UserID")) == user_id), None)
    accounts = [
        {"user_id": user_id, "name": _account_name(main) if main else "Library"}
    ]
    accounts += [
        {"user_id": str(u["UserID"]), "name": _account_name(u)}
        for u in users
        if u.get("UserID") and str(u["UserID"]) != user_id
    ]
    return accounts


def _normalise(raw: Mapping[str, Any]) -> dict[str, Any]:
    status = (raw.get("status") or "").strip()
    return {
        "hold_id": str(raw.get("holdID") or ""),
        "title": raw.get("title"),
        "author": raw.get("author"),
        "status": status,
        "status_code": raw.get("statusCode"),
        "pickup_location": raw.get("pickupLocation"),
        "pickup_expiry": _parse_ms_date(raw.get("pickupExpiry")),
        "pickup_by": raw.get("pickupExpiryDisplay") or None,
        "ready": bool(raw.get("readyForPickup") or raw.get("canBeCollected")),
        "in_transit": "transit" in status.lower(),
        "placed": status.upper() == "PLACED",
    }


async def _post(
    session: aiohttp.ClientSession,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    *,
    failure_is_auth: bool,
) -> dict[str, Any]:
    """POST and return the unwrapped ``d`` object, raising on any failure."""
    try:
        async with session.post(
            url,
            params={"rnd": str(random.random())},
            headers=headers,
            json=body,
            timeout=aiohttp.ClientTimeout(total=30),
        ) as resp:
            status = resp.status
            content_type = resp.headers.get("content-type", "")
            text = await resp.text()
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise ApiError(str(err)) from err

    if status in (401, 403):
        raise AuthError(f"HTTP {status}: {_snippet(text)}")
    if status >= 400:
        raise ApiError(f"HTTP {status}: {_snippet(text)}")

    try:
        payload = json.loads(text)
    except ValueError as err:
        if _STUB_RE.match(text.strip()):
            raise AuthError("Session not accepted by the library service") from err
        raise ApiError(
            f"Response was not valid JSON (HTTP {status}, {content_type}): "
            f"{_snippet(text)}"
        ) from err

    data = payload.get("d") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ApiError(f"Unexpected response shape: {_snippet(text)}")

    if not data:
        raise AuthError("Session not accepted by the library service")

    if data.get("status") != "success":
        message = str(data.get("statusmessage") or data.get("status") or "")
        if failure_is_auth or any(hint in message.lower() for hint in _AUTH_HINTS):
            raise AuthError(message or "Rejected by library service")
        raise ApiError(message or "API reported failure")

    return data


async def _check_session(
    session: aiohttp.ClientSession, conf: Mapping[str, Any], token: str
) -> dict[str, Any]:
    """LoginCheckSession: turns an AuthToken into a SessionID and account list."""
    locale = conf.get(CONF_LOCALE, DEFAULT_LOCALE)
    headers = {
        "content-type": "application/json; charset=utf-8",
        "accept": "application/json, text/javascript, */*; q=0.01",
        "accept-language": "en-AU,en;q=0.9",
        "user-agent": USER_AGENT,
        "x-apppackage": APP_PACKAGE,
        "x-appversion": APP_VERSION,
        "x-appbuild": APP_BUILD,
        "x-devicesession": ZERO_GUID,
        "x-session": token,
    }
    body = {
        "AppID": conf[CONF_APP_ID],
        "TemplateID": conf[CONF_APP_ID],
        "SessionID": ZERO_GUID,
        "DeviceID": conf[CONF_DEVICE_ID],
        "Locale": locale,
        "UserID": "",
        "Request": {
            "AppID": conf[CONF_APP_ID],
            "TemplateID": conf[CONF_APP_ID],
            "DeviceID": conf[CONF_DEVICE_ID],
            "AppVersion": APP_VERSION,
            "PackageName": APP_PACKAGE,
            **DEVICE_INFO,
            "Locale": locale,
            "AppBuild": APP_BUILD,
            "AuthToken": token,
        },
    }
    return await _post(
        session, CHECK_SESSION_URL, headers, body, failure_is_auth=True
    )


def _session_id(data: Mapping[str, Any]) -> str:
    detail2 = data.get("Detail2")
    session_id = detail2.get("SessionID") if isinstance(detail2, dict) else None
    if not session_id:
        raise ApiError("Session check response contained no SessionID")
    return str(session_id)


async def async_refresh_session(
    session: aiohttp.ClientSession, conf: Mapping[str, Any]
) -> dict[str, Any]:
    """Re-run LoginCheckSession with the stored AuthToken (no PIN needed).

    Returns a fresh SessionID and the current list of accounts, so linked
    accounts that were added or removed in the app are picked up.
    """
    data = await _check_session(session, conf, conf[CONF_SESSION])
    users = [u for u in (data.get("Detail") or []) if isinstance(u, dict)]
    return {
        CONF_DEVICE_SESSION: _session_id(data),
        CONF_ACCOUNTS: _accounts_from(users, str(conf[CONF_USER_ID])),
    }


async def async_authenticate(
    session: aiohttp.ClientSession, conf: Mapping[str, Any]
) -> dict[str, Any]:
    """Log in with card number + PIN.

    Two calls, as the app does: LoginPreSession (card + PIN -> AuthToken), then
    LoginCheckSession (AuthToken -> SessionID). Returns the values to merge into
    the config entry: user id, session token, template id, session id and the
    list of accounts (the logged-in account first, then any linked accounts).
    """
    card = str(conf[CONF_CARD_NUMBER]).strip()

    headers = {
        "content-type": "application/json; charset=utf-8",
        "accept": "application/json, text/javascript, */*; q=0.01",
        "accept-language": "en-AU,en;q=0.9",
        "user-agent": LOGIN_USER_AGENT,
        "origin": ORIGIN,
        "referer": f"{ORIGIN}/v4/Auth.aspx",
        "x-requested-with": "XMLHttpRequest",
    }
    body = {
        "AppID": conf[CONF_APP_ID],
        "TemplateID": conf[CONF_APP_ID],
        "DeviceID": conf[CONF_DEVICE_ID],
        "Locale": conf.get(CONF_LOCALE, DEFAULT_LOCALE),
        "UserID": card,
        "Request": {
            "UserID": card,
            "Password": conf[CONF_PIN],
            "StoreCredentials": False,
            "Name": "",
        },
    }
    data = await _post(session, LOGIN_URL, headers, body, failure_is_auth=True)

    users = [u for u in (data.get("Detail") or []) if isinstance(u, dict)]
    user = (
        next((u for u in users if str(u.get("UserID")) == card), None)
        or next((u for u in users if u.get("isPrimary")), None)
        or (users[0] if users else None)
    )
    if user is None:
        raise ApiError("Login response contained no account")

    token = user.get("AuthToken") or next(
        (u["AuthToken"] for u in users if u.get("AuthToken")), None
    )
    if not token:
        raise AuthError("Login response contained no AuthToken")

    checked = await _check_session(session, conf, token)
    user_id = str(user.get("UserID") or card)

    return {
        CONF_USER_ID: user_id,
        CONF_SESSION: token,
        CONF_TEMPLATE_ID: user.get("InstitutionAppID") or conf[CONF_APP_ID],
        CONF_DEVICE_SESSION: _session_id(checked),
        CONF_ACCOUNTS: _accounts_from(users, user_id),
    }


async def async_get_holds(
    session: aiohttp.ClientSession,
    conf: Mapping[str, Any],
    user_id: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch and normalise holds for one account (default: the logged-in one)."""
    uid = user_id or conf[CONF_USER_ID]
    headers = {
        "content-type": "application/json; charset=utf-8",
        "accept": "application/json, text/javascript, */*; q=0.01",
        "accept-language": "en-AU,en;q=0.9",
        "user-agent": USER_AGENT,
        "x-apppackage": APP_PACKAGE,
        "x-appversion": APP_VERSION,
        "x-appbuild": APP_BUILD,
        "x-devicesession": conf[CONF_DEVICE_SESSION],
        "x-session": conf[CONF_SESSION],
    }
    body = {
        "AppID": conf[CONF_APP_ID],
        "TemplateID": conf[CONF_TEMPLATE_ID],
        "SessionID": conf[CONF_DEVICE_SESSION],
        "DeviceID": conf[CONF_DEVICE_ID],
        "Locale": conf.get(CONF_LOCALE, DEFAULT_LOCALE),
        "UserID": uid,
        "Request": {"UserID": uid},
    }
    data = await _post(session, HOLDS_URL, headers, body, failure_is_auth=False)
    return [_normalise(item) for item in (data.get("Detail") or [])]
