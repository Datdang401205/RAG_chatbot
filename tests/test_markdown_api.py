import os
import re
import uuid

os.environ.setdefault("INVITE_CODE", "test-invite")
os.environ.setdefault("TOKEN_SECRET", "test-secret")
os.environ.setdefault("WEB_ORIGIN", "http://localhost:3000")
os.environ.setdefault("DISABLE_WARMUP", "1")

import pytest
from fastapi.testclient import TestClient
from langchain_core.documents import Document
from types import SimpleNamespace

from backend import api, auth as auth_mod, documents as docs_api, state
from src import config, db
from src.markdown import markdown_path


@pytest.fixture
def client(tmp_path, monkeypatch, fake_store):
    db.reset_connections()
    auth_mod.reset_auth_throttle()
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "app.db")
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(config, "MARKDOWN_DIR", tmp_path / "markdown")
    monkeypatch.setattr(docs_api.upload, "submit", lambda doc_id: None)
    fake = SimpleNamespace(store=fake_store, answer_chain=None)
    api.app.dependency_overrides[api.runtime_dep] = lambda: fake
    monkeypatch.setattr(state, "wait_for_runtime", lambda: fake)
    state._warmup_event.set()
    state._sessions.clear()
    state._day.update(key="", count=0)
    with TestClient(api.app) as test_client:
        yield test_client, tmp_path, fake_store
    api.app.dependency_overrides.clear()
    db.reset_connections()
    auth_mod.reset_auth_throttle()


def auth_with_user(client, email="md-user@example.com", password="password123"):
    response = client.post(
        "/auth/register",
        json={"email": email, "password": password, "invite_code": "test-invite"},
    )
    if response.status_code == 409:
        response = client.post(
            "/auth/login", json={"email": email, "password": password}
        )
    assert response.status_code in (200, 201), response.text
    body = response.json()
    return {"Authorization": f"Bearer {body['token']}"}, body["user"]["id"]


def auth(client):
    headers, _ = auth_with_user(client)
    return headers


def _row(name="report.pdf", parser="markitdown", owner_id=None):
    row, created = db.create_document(
        filename=name,
        sha256=uuid.uuid4().hex,
        ext=".pdf",
        size_bytes=12,
        parser=parser,
        status="ready",
        owner_id=owner_id,
    )
    assert created
    return row


def _write_markdown(row, text):
    path = markdown_path(row["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_markdown_routes_require_auth(client):
    test_client, _, _ = client
    row = _row()
    _write_markdown(row, "# Secret")
    paths = [
        ("get", f"/documents/{row['id']}/markdown", None),
        ("get", f"/documents/{row['id']}/markdown/download", None),
        ("post", f"/documents/{row['id']}/reparse", {"json": {"backend": "markitdown"}}),
    ]
    for method, path, kwargs in paths:
        response = getattr(test_client, method)(path, **(kwargs or {}))
        assert response.status_code == 401, path
        assert response.json()["code"] == "unauthorized"


def test_markdown_endpoint_truncates_and_reports_parser(client):
    test_client, _, _ = client
    row = _row()
    _write_markdown(row, "x" * 200_050)

    response = test_client.get(
        f"/documents/{row['id']}/markdown", headers=auth(test_client)
    )

    assert response.status_code == 200
    body = response.json()
    assert body["truncated"] is True
    assert len(body["text"]) == 200_000
    assert body["parser"] == "markitdown"


def test_download_sanitizes_filename(client):
    test_client, _, _ = client
    row = _row("../../Bä d? name.pdf")
    _write_markdown(row, "# Hello")

    response = test_client.get(
        f"/documents/{row['id']}/markdown/download", headers=auth(test_client)
    )

    assert response.status_code == 200
    assert response.text == "# Hello"
    disposition = response.headers["content-disposition"]
    filename = re.search(r'filename="([^"]+)"', disposition).group(1)
    assert re.fullmatch(r"[A-Za-z0-9._-]+\.md", filename)
    assert ".." not in filename and " " not in filename and "?" not in filename


def test_reparse_swaps_vectors_and_keeps_stored_markdown(client, monkeypatch):
    test_client, _, store = client
    headers, uid = auth_with_user(test_client)
    row = _row(owner_id=uid)
    path = _write_markdown(row, "# Original")
    store.add_documents(
        [Document(page_content="old", metadata={"doc_id": row["id"], "source": "report.pdf"})],
        ["old-chunk"],
    )
    assert "old-chunk" in store.chunks

    response = test_client.post(
        f"/documents/{row['id']}/reparse",
        json={"backend": "markitdown"},
        headers=headers,
    )

    assert response.status_code == 200
    assert "old-chunk" not in store.chunks
    assert path.is_file() and path.read_text(encoding="utf-8") == "# Original"
    assert db.get_document(row["id"])["status"] == "uploaded"
    assert db.get_document(row["id"])["parser"] == "markitdown"

    store.add_documents(
        [Document(page_content="new", metadata={"doc_id": row["id"], "source": "report.pdf"})],
        ["new-chunk"],
    )
    assert "new-chunk" in store.chunks


def test_reparse_rejects_llamaparse_without_key(client, monkeypatch):
    test_client, _, _ = client
    headers, uid = auth_with_user(test_client)
    row = _row(owner_id=uid)
    monkeypatch.setattr(config, "LLAMA_CLOUD_API_KEY", "")

    response = test_client.post(
        f"/documents/{row['id']}/reparse",
        json={"backend": "llamaparse"},
        headers=headers,
    )

    assert response.status_code == 400
    assert response.json()["code"] == "llama_key_missing"
