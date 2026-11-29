import os
from dataclasses import dataclass

from src import config

API_VERSION = "1.0.0"


@dataclass(frozen=True)
class Settings:
    app_password: str
    token_secret: str
    web_origins: tuple[str, ...]
    production: bool
    session_limit: int
    session_window: int
    warmup_timeout: int


def _int_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except (TypeError, ValueError):
        return default


def load_settings() -> Settings:
    production = os.getenv("ENVIRONMENT", "").strip().lower() in {
        "prod",
        "production",
    } or bool(os.getenv("RENDER"))
    password = os.getenv("APP_PASSWORD", "").strip()
    secret = os.getenv("TOKEN_SECRET", "").strip()
    if production and (not password or not secret):
        raise RuntimeError("APP_PASSWORD and TOKEN_SECRET are required in production")
    raw_origins = os.getenv("WEB_ORIGIN", "http://localhost:3000")
    origins = tuple(
        value.strip().rstrip("/")
        for value in raw_origins.split(",")
        if value.strip()
    )
    return Settings(
        app_password=password,
        token_secret=secret,
        web_origins=origins,
        production=production,
        session_limit=_int_env("SESSION_CALL_LIMIT", 10),
        session_window=_int_env("SESSION_WINDOW_SECONDS", 60),
        warmup_timeout=_int_env("WARMUP_TIMEOUT_SECONDS", 180),
    )


settings = load_settings()
