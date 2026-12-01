import os
from dataclasses import dataclass

from src import config

API_VERSION = "1.0.0"


@dataclass(frozen=True)
class Settings:
    invite_code: str
    database_url: str
    token_secret: str
    web_origins: tuple[str, ...]
    production: bool
    session_limit: int
    session_window: int
    warmup_timeout: int
    profile: str = "default"
    ephemeral: bool = False
    seed_docs: bool = False
    uploads_enabled: bool = True
    max_uploaded_docs: int = 20
    memory_limit_mb: int = 2048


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
    invite_code = os.getenv("INVITE_CODE", "").strip()
    database_url = os.getenv("DATABASE_URL", "").strip()
    secret = os.getenv("TOKEN_SECRET", "").strip()
    if production and (not invite_code or not secret):
        raise RuntimeError("INVITE_CODE and TOKEN_SECRET are required in production")
    if production and config.FREE_PROFILE and not database_url:
        raise RuntimeError(
            "DATABASE_URL is required in production with the free profile"
        )
    raw_origins = os.getenv("WEB_ORIGIN", "http://localhost:3000")
    origins = tuple(
        value.strip().rstrip("/")
        for value in raw_origins.split(",")
        if value.strip()
    )
    return Settings(
        invite_code=invite_code,
        database_url=database_url,
        token_secret=secret,
        web_origins=origins,
        production=production,
        session_limit=_int_env("SESSION_CALL_LIMIT", 10),
        session_window=_int_env("SESSION_WINDOW_SECONDS", 60),
        warmup_timeout=_int_env("WARMUP_TIMEOUT_SECONDS", 180),
        profile=config.DEPLOY_PROFILE or "default",
        ephemeral=config.FREE_PROFILE,
        seed_docs=config.FREE_PROFILE and bool(config.FREE_SEED_FILES),
        uploads_enabled=True,
        max_uploaded_docs=int(config.MAX_UPLOADED_DOCS),
        memory_limit_mb=int(config.MEMORY_LIMIT_MB),
    )


settings = load_settings()
