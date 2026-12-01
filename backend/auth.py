import base64
from collections import deque
import hashlib
import hmac
import json
import threading
import time
from typing import Annotated

from fastapi import Header

from backend.errors import ApiError
from backend.settings import settings

TOKEN_TTL = 12 * 60 * 60
AUTH_THROTTLE_LIMIT = 5
AUTH_THROTTLE_WINDOW = 60

_THROTTLE_LOCK = threading.Lock()
_AUTH_ATTEMPTS: dict[str, deque[float]] = {}


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_token(
    user_id: str,
    email: str,
    secret: str | None = None,
    ttl: int | None = None,
) -> str:
    now = int(time.time())
    token_ttl = TOKEN_TTL if ttl is None else ttl
    signing_secret = settings.token_secret if secret is None else secret
    payload = {
        "sid": user_id,
        "uid": user_id,
        "email": email,
        "iat": now,
        "exp": now + token_ttl,
    }
    body = _encode(json.dumps(payload, separators=(",", ":")).encode())
    signature = hmac.new(
        signing_secret.encode("utf-8"), body.encode(), hashlib.sha256
    ).digest()
    return f"{body}.{_encode(signature)}"


def verify_token(token: str, secret: str | None = None) -> dict | None:
    try:
        signing_secret = settings.token_secret if secret is None else secret
        body, signature = token.split(".", 1)
        expected = hmac.new(
            signing_secret.encode("utf-8"), body.encode(), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(_decode(signature), expected):
            return None
        payload = json.loads(_decode(body))
        if not isinstance(payload, dict):
            return None
        if int(payload.get("exp", 0)) <= int(time.time()):
            return None
        if not payload.get("sid") or not payload.get("uid"):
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


def check_auth_throttle(ip: str, email: str) -> None:
    keys: list[str] = []
    clean_ip = (ip or "").strip()
    if clean_ip:
        keys.append(f"ip:{clean_ip}")
    clean_email = (email or "").strip().lower()
    if clean_email:
        keys.append(f"email:{clean_email}")
    if not keys:
        return

    now = time.monotonic()
    cutoff = now - AUTH_THROTTLE_WINDOW
    with _THROTTLE_LOCK:
        for key in keys:
            bucket = _AUTH_ATTEMPTS.get(key)
            if bucket is None:
                continue
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if not bucket:
                _AUTH_ATTEMPTS.pop(key, None)
            elif len(bucket) >= AUTH_THROTTLE_LIMIT:
                raise ApiError(
                    "too_many_attempts",
                    "Too many sign-in attempts. Please wait a minute and try again.",
                    429,
                )
        for key in keys:
            _AUTH_ATTEMPTS.setdefault(key, deque()).append(now)


def reset_auth_throttle() -> None:
    with _THROTTLE_LOCK:
        _AUTH_ATTEMPTS.clear()
