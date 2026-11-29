import base64
import hashlib
import hmac
import json
import time
import uuid
from typing import Annotated

from fastapi import Header

from backend.errors import ApiError
from backend.settings import settings

TOKEN_TTL = 12 * 60 * 60


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def check_password(password: str) -> bool:
    supplied = password.encode("utf-8")
    expected = settings.app_password.encode("utf-8")
    return hmac.compare_digest(supplied, expected)


def issue_token() -> str:
    now = int(time.time())
    payload = {"sid": uuid.uuid4().hex, "iat": now, "exp": now + TOKEN_TTL}
    body = _encode(json.dumps(payload, separators=(",", ":")).encode())
    signature = hmac.new(
        settings.token_secret.encode("utf-8"), body.encode(), hashlib.sha256
    ).digest()
    return f"{body}.{_encode(signature)}"


def verify_token(token: str) -> dict | None:
    try:
        body, signature = token.split(".", 1)
        expected = hmac.new(
            settings.token_secret.encode("utf-8"), body.encode(), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(_decode(signature), expected):
            return None
        payload = json.loads(_decode(body))
        if not isinstance(payload, dict):
            return None
        if int(payload.get("exp", 0)) <= int(time.time()):
            return None
        if not payload.get("sid"):
            return None
        return payload
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def require_session(
    authorization: Annotated[str | None, Header()] = None,
) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise ApiError("unauthorized", "Please sign in again.", 401)
    payload = verify_token(authorization[7:].strip())
    if payload is None:
        raise ApiError("unauthorized", "Please sign in again.", 401)
    return payload
