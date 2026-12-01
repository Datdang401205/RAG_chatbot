import base64
import hashlib
import hmac
import json
import os
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from backend import api, auth as auth_mod, state, users
from src import config, db


@pytest.fixture
def client(tmp_path, monkeypatch):
    db.reset_connections()
    auth_mod.reset_auth_throttle()
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "app.db")
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path)
    state._warmup_event.set()
    state._sessions.clear()
    with TestClient(api.app) as test_client:
        yield test_client, tmp_path / "app.db"
    db.reset_connections()
    auth_mod.reset_auth_throttle()


def test_register_login_and_me_flow(client):
    c, db_path = client
    reg = c.post(
        "/auth/register",
        json={
            "email": "  Alice@Example.COM ",
            "password": "correct-horse-battery",
            "invite_code": "test-invite",
        },
    )
    assert reg.status_code == 201, reg.text
    body = reg.json()
    assert body["user"]["email"] == "alice@example.com"
    assert body["user"]["id"]
    token = body["token"]

    # Password stored as scrypt hash, never plaintext
    with sqlite3.connect(db_path) as conn:
        pw_hash = conn.execute(
            "SELECT password_hash FROM users WHERE email = ?", ("alice@example.com",)
        ).fetchone()[0]
    assert pw_hash.startswith("scrypt$")
    assert "correct-horse-battery" not in pw_hash

    # /auth/me returns user identity
    me = c.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json() == body["user"]

    # Login works with normalized email
    login = c.post(
        "/auth/login",
        json={"email": "ALICE@example.com", "password": "correct-horse-battery"},
    )
    assert login.status_code == 200
    assert login.json()["user"] == body["user"]


def test_register_validation_errors(client):
    c, _ = client

    # Wrong invite -> 403 invalid_invite
    r = c.post(
        "/auth/register",
        json={"email": "a@b.com", "password": "password123", "invite_code": "nope"},
    )
    assert r.status_code == 403
    assert r.json()["code"] == "invalid_invite"

    # Bad email -> 400 invalid_email
    r = c.post(
        "/auth/register",
        json={"email": "not-an-email", "password": "password123", "invite_code": "test-invite"},
    )
    assert r.status_code == 400
    assert r.json()["code"] == "invalid_email"

    # Short password -> 400 weak_password
    r = c.post(
        "/auth/register",
        json={"email": "a@b.com", "password": "short", "invite_code": "test-invite"},
    )
    assert r.status_code == 400
    assert r.json()["code"] == "weak_password"

    # Too long password -> 400 weak_password
    r = c.post(
        "/auth/register",
        json={"email": "a@b.com", "password": "x" * 129, "invite_code": "test-invite"},
    )
    assert r.status_code == 400
    assert r.json()["code"] == "weak_password"

    # Duplicate email (case-insensitive) -> 409 email_taken
    auth_mod.reset_auth_throttle()
    ok = c.post(
        "/auth/register",
        json={"email": "dup@example.com", "password": "password123", "invite_code": "test-invite"},
    )
    assert ok.status_code == 201
    dup = c.post(
        "/auth/register",
        json={"email": "DUP@Example.com", "password": "password123", "invite_code": "test-invite"},
    )
    assert dup.status_code == 409
    assert dup.json()["code"] == "email_taken"


def test_login_invalid_credentials_same_code(client):
    c, _ = client
    c.post(
        "/auth/register",
        json={"email": "bob@example.com", "password": "password123", "invite_code": "test-invite"},
    )
    wrong_pw = c.post(
        "/auth/login", json={"email": "bob@example.com", "password": "wrong-password"}
    )
    unknown = c.post(
        "/auth/login", json={"email": "nobody@example.com", "password": "password123"}
    )
    assert wrong_pw.status_code == 401
    assert unknown.status_code == 401
    assert wrong_pw.json()["code"] == "incorrect_credentials"
    assert unknown.json()["code"] == "incorrect_credentials"


def test_legacy_token_without_uid_is_rejected(client):
    c, _ = client
    payload = {"sid": "legacy", "iat": int(time.time()), "exp": int(time.time()) + 3600}
    raw = json.dumps(payload, separators=(",", ":")).encode()
    body = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    sig = hmac.new(b"test-secret", body.encode(), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode().rstrip("=")
    legacy_token = f"{body}.{sig_b64}"

    r = c.get("/auth/me", headers={"Authorization": f"Bearer {legacy_token}"})
    assert r.status_code == 401
    assert r.json()["code"] == "unauthorized"


def test_auth_throttle_429(client):
    c, _ = client
    for i in range(5):
        r = c.post(
            "/auth/login",
            json={"email": f"u{i}@example.com", "password": "wrong-password"},
        )
        assert r.status_code == 401
    blocked = c.post(
        "/auth/login",
        json={"email": "u99@example.com", "password": "wrong-password"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "too_many_attempts"


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="Set TEST_DATABASE_URL to run Postgres user store test",
)
def test_postgres_user_roundtrip():
    url = os.environ["TEST_DATABASE_URL"]
    email = f"pg-{int(time.time())}@example.com"
    created = users.create_user(email, "password123", database_url=url)
    assert users.authenticate(email, "password123", database_url=url) == created
    assert users.get_user(created["id"], database_url=url) == created
