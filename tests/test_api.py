import json
import os
from dataclasses import replace
from types import SimpleNamespace

os.environ.setdefault("INVITE_CODE", "test-invite")
os.environ.setdefault("TOKEN_SECRET", "test-secret")
os.environ.setdefault("WEB_ORIGIN", "http://localhost:3000")
os.environ.setdefault("DISABLE_WARMUP", "1")

import pytest
from fastapi.testclient import TestClient
from langchain_core.documents import Document

from backend import api, auth as auth_mod, chat as chat_stream, documents as docs_api, state
from src import config, db


class FakeCollection:
    def count(self):
        return 1


class FakeStore:
    _collection = FakeCollection()

    def similarity_search_with_score(self, question, k=4, filter=None):
        doc = Document(
            page_content="Vantara annual report revenue grew.",
            metadata={"source": "vantara_annual_report_2025.pdf", "page": 2, "doc_id": "d1"},
        )
        return [(doc, 0.2)]

    def get(self, where=None, include=None):
        return {"ids": [], "metadatas": []}

    def delete(self, ids=None):
        return None


class FakeRuntime:
    store = FakeStore()
    answer_chain = None


class FakeAnswerChain:
    def stream(self, payload):
        return iter(
            [
                SimpleNamespace(content="Vantara "),
                SimpleNamespace(content="revenue grew [1]."),
            ]
        )


@pytest.fixture
def client(tmp_path, monkeypatch):
    db.reset_connections()
    auth_mod.reset_auth_throttle()
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "app.db")
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(docs_api.upload, "submit", lambda doc_id: None)
    fake = FakeRuntime()
    fake.answer_chain = FakeAnswerChain()
    api.app.dependency_overrides[api.runtime_dep] = lambda: fake
    monkeypatch.setattr(state, "wait_for_runtime", lambda: fake)
    state._warmup_event.set()
    state._sessions.clear()
    state._day.update(key="", count=0)
    with TestClient(api.app) as test_client:
        yield test_client
    api.app.dependency_overrides.clear()
    db.reset_connections()
    auth_mod.reset_auth_throttle()


def token(client, email="user@example.com", password="password123"):
    response = client.post(
        "/auth/register",
        json={"email": email, "password": password, "invite_code": "test-invite"},
    )
    if response.status_code == 409:
        response = client.post(
            "/auth/login",
            json={"email": email, "password": password},
        )
    assert response.status_code in (200, 201), response.text
    return response.json()["token"]


def auth(client, email="user@example.com"):
    return {"Authorization": f"Bearer {token(client, email=email)}"}


def parse_sse(text):
    events = []
    name = None
    data = []
    def flush():
        nonlocal name, data
        if not name:
            return
        raw = "".join(data)
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        events.append((name, value))
        name = None
        data = []

    for line in text.splitlines():
        if line.startswith("event:"):
            flush()
            name = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data.append(line.split(":", 1)[1].strip())
        elif not line:
            flush()
    flush()
    return events


def test_health_is_public_and_cheap(client, monkeypatch):
    def fail():
        raise AssertionError("health loaded runtime")

    monkeypatch.setattr(state, "runtime", fail)
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert "ready" in data
    assert data["profile"] in {"default", "free"}
    assert isinstance(data["ephemeral"], bool)
    assert isinstance(data["seed_docs"], bool)
    assert isinstance(data["uploads_enabled"], bool)


def test_health_reports_free_profile(client, monkeypatch):
    monkeypatch.setattr(
        api,
        "settings",
        replace(
            api.settings,
            profile="free",
            ephemeral=True,
            seed_docs=True,
            uploads_enabled=True,
        ),
    )
    data = client.get("/health").json()
    assert data["profile"] == "free"
    assert data["ephemeral"] is True
    assert data["seed_docs"] is True
    assert data["uploads_enabled"] is True


def test_login_and_auth_on_all_other_routes(client):
    assert (
        client.post(
            "/auth/login", json={"email": "nobody@example.com", "password": "wrong"}
        ).status_code
        == 401
    )
    cases = [
        ("get", "/auth/me", None),
        ("get", "/documents", None),
        ("post", "/documents", {"files": {"files": ("a.txt", b"hello", "text/plain")}}),
        ("delete", "/documents/d1", None),
        ("post", "/documents/d1/retry", None),
        ("get", "/stats", None),
        (
            "post",
            "/chat",
            {"json": {"question": "hi", "history": [], "k": 4}},
        ),
    ]
    for method, path, kwargs in cases:
        kwargs = kwargs or {}
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code == 401, path
        assert response.json()["code"] == "unauthorized"


def test_chat_sse_sequence(client):
    db.create_document(
        filename="vantara_annual_report_2025.pdf",
        sha256="seed-sha-1",
        ext=".pdf",
        size_bytes=100,
        parser="local",
        status="ready",
        doc_id="d1",
        is_seed=True,
    )
    with client.stream(
        "POST",
        "/chat",
        headers=auth(client),
        json={"question": "revenue?", "history": [], "k": 4},
    ) as response:
        assert response.status_code == 200
        events = parse_sse("\n".join(response.iter_lines()))
    names = [name for name, _ in events]
    assert names[0] == "sources"
    assert names[1:3] == ["token", "token"]
    assert names[-1] == "done"
    assert events[0][1][0]["n"] == 1
    assert len(events[0][1][0]["text"]) <= 300
    assert events[-1][1]["latency_ms"] >= 0


def test_chat_rate_limit_error_event(client, monkeypatch):
    monkeypatch.setattr(
        chat_stream.state, "reserve_call", lambda sid, ip=None: (False, "session_limit")
    )
    response = client.post(
        "/chat",
        headers=auth(client),
        json={"question": "revenue?", "history": [], "k": 4},
    )
    events = parse_sse(response.text)
    assert events[0][0] == "error"
    assert events[0][1]["code"] == "session_limit"


def test_chat_warmup_timeout_is_a_friendly_error_event(client, monkeypatch):
    def too_slow():
        raise state.WarmupTimeout("Mô hình đang chuẩn bị quá lâu.")

    monkeypatch.setattr(chat_stream.state, "wait_for_runtime", too_slow)
    response = client.post(
        "/chat",
        headers=auth(client),
        json={"question": "revenue?", "history": [], "k": 4},
    )
    events = parse_sse(response.text)
    assert events[0][0] == "error"
    assert events[0][1]["code"] == "warming_up"
    assert "chuẩn bị" in events[0][1]["message"]


def test_cors_only_allows_configured_origin(client):
    allowed = client.get("/health", headers={"Origin": "http://localhost:3000"})
    denied = client.get("/health", headers={"Origin": "https://evil.example"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert "access-control-allow-origin" not in denied.headers


def test_upload_validation_is_reused(client):
    bad = client.post(
        "/documents",
        headers=auth(client),
        files={"files": ("bad.exe", b"x", "application/octet-stream")},
    )
    assert bad.status_code == 400
    assert bad.json()["code"] == "invalid_upload"

    good = client.post(
        "/documents",
        headers=auth(client),
        files={"files": ("note.txt", b"zebra-742", "text/plain")},
    )
    assert good.status_code == 200
    assert good.json()[0]["status"] == "uploaded"
