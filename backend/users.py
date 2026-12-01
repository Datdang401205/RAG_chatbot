from contextlib import closing
from datetime import datetime, timezone
import hashlib
import hmac
import os
from pathlib import Path
import sqlite3
import threading
import uuid

from src import config

_CREATE_USERS_SQL = (
    "CREATE TABLE IF NOT EXISTS users ("
    "id TEXT PRIMARY KEY, "
    "email TEXT UNIQUE NOT NULL, "
    "password_hash TEXT NOT NULL, "
    "created_at TEXT NOT NULL)"
)

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_DUMMY_SALT = b"\x00" * 16
_DUMMY_HASH = hashlib.scrypt(
    b"dummy-password",
    salt=_DUMMY_SALT,
    n=_SCRYPT_N,
    r=_SCRYPT_R,
    p=_SCRYPT_P,
    dklen=_SCRYPT_DKLEN,
)

_PG_INIT_LOCK = threading.Lock()
_INITIALIZED_PG_URLS: set[str] = set()


class EmailTakenError(Exception):
    """Raised when registering an email address that already exists."""


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_email(email: str) -> bool:
    if not isinstance(email, str):
        return False
    normalized = normalize_email(email)
    if not normalized or len(normalized) > 254:
        return False
    if any(ch.isspace() for ch in normalized):
        return False
    if normalized.count("@") != 1:
        return False
    local, domain = normalized.split("@", 1)
    if not local or len(local) > 64 or not domain or "." not in domain:
        return False
    return all(domain.split("."))


def validate_password(password: str) -> bool:
    return isinstance(password, str) and 8 <= len(password) <= 128


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${salt.hex()}${digest.hex()}"


def _dummy_verify(password: str) -> None:
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=_DUMMY_SALT,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    hmac.compare_digest(derived, _DUMMY_HASH)


def _verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, hash_hex = stored.split("$", 2)
        if scheme != "scrypt":
            _dummy_verify(password)
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except (ValueError, AttributeError):
        _dummy_verify(password)
        return False
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=len(expected),
    )
    return hmac.compare_digest(derived, expected)


def _resolve_database_url(database_url: str | None) -> str:
    if database_url is not None:
        return database_url.strip()
    return os.getenv("DATABASE_URL", "").strip()


def _sqlite_connect() -> sqlite3.Connection:
    path = Path(config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.execute(_CREATE_USERS_SQL)
    conn.commit()
    return conn


def _pg_connect(url: str):
    import psycopg

    conn = psycopg.connect(url)
    if url not in _INITIALIZED_PG_URLS:
        with _PG_INIT_LOCK:
            if url not in _INITIALIZED_PG_URLS:
                with conn.cursor() as cur:
                    cur.execute(_CREATE_USERS_SQL)
                conn.commit()
                _INITIALIZED_PG_URLS.add(url)
    return conn


def create_user(
    email: str, password: str, database_url: str | None = None
) -> dict:
    normalized = normalize_email(email)
    user_id = uuid.uuid4().hex
    password_hash = _hash_password(password)
    created_at = _now()
    url = _resolve_database_url(database_url)

    if url:
        import psycopg

        with _pg_connect(url) as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO users (id, email, password_hash, created_at) "
                        "VALUES (%s, %s, %s, %s)",
                        (user_id, normalized, password_hash, created_at),
                    )
                conn.commit()
            except psycopg.errors.UniqueViolation as exc:
                conn.rollback()
                raise EmailTakenError(normalized) from exc
    else:
        with closing(_sqlite_connect()) as conn:
            try:
                with conn:
                    conn.execute(
                        "INSERT INTO users (id, email, password_hash, created_at) "
                        "VALUES (?, ?, ?, ?)",
                        (user_id, normalized, password_hash, created_at),
                    )
            except sqlite3.IntegrityError as exc:
                raise EmailTakenError(normalized) from exc

    return {"id": user_id, "email": normalized}


def authenticate(
    email: str, password: str, database_url: str | None = None
) -> dict | None:
    normalized = normalize_email(email)
    url = _resolve_database_url(database_url)
    row = None

    if url:
        with _pg_connect(url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, email, password_hash FROM users WHERE email = %s",
                    (normalized,),
                )
                row = cur.fetchone()
    else:
        with closing(_sqlite_connect()) as conn:
            row = conn.execute(
                "SELECT id, email, password_hash FROM users WHERE email = ?",
                (normalized,),
            ).fetchone()

    if row is None:
        _dummy_verify(password)
        return None
    user_id, user_email, password_hash = row
    if not _verify_password(password, password_hash):
        return None
    return {"id": user_id, "email": user_email}


def get_user(user_id: str, database_url: str | None = None) -> dict | None:
    url = _resolve_database_url(database_url)
    row = None

    if url:
        with _pg_connect(url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, email FROM users WHERE id = %s",
                    (user_id,),
                )
                row = cur.fetchone()
    else:
        with closing(_sqlite_connect()) as conn:
            row = conn.execute(
                "SELECT id, email FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()

    if row is None:
        return None
    return {"id": row[0], "email": row[1]}
