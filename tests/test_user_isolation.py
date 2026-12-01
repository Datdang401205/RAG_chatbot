import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from langchain_core.documents import Document

from backend import api, auth as auth_mod, documents as docs_api, state
from src import config, db


class RecordingStore:
    def __init__(self):
        self.last_filter = "UNSET"
        self.calls = 0

    def similarity_search_with_score(self, question, k=4, filter=None):
        self.calls += 1
        self.last_filter = filter
        allowed = set((filter or {}).get("doc_id", {}).get("$in", []))
        docs = [
            Document(
                page_content="Alice secret note",
                metadata={"source": "alice.txt", "page": 1, "doc_id": "doc-alice"},
            ),
            Document(
                page_content="Bob secret note",
                metadata={"source": "bob.txt", "page": 1, "doc_id": "doc-bob"},
            ),
            Document(
                page_content="Shared sample",
                metadata={"source": "seed.pdf", "page": 1, "doc_id": "doc-seed"},
            ),
        ]
        matched = [
            (d, 0.1)
            for d in docs
            if filter is None or d.metadata["doc_id"] in allowed
        ]
        return matched[:k]

    def get(self, where=None, include=None):
        return {"ids": [], "metadatas": []}

    def delete(self, ids=None):
        return None


class FakeAnswerChain:
    def stream(self, payload):
        return iter([SimpleNamespace(content="ok")])


@pytest.fixture
def env(tmp_path, monkeypatch):
    db.reset_connections()
    auth_mod.reset_auth_throttle()
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "app.db")
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(config, "MARKDOWN_DIR", tmp_path / "markdown")
    monkeypatch.setattr(docs_api.upload, "submit", lambda doc_id: None)
    store = RecordingStore()
    fake = SimpleNamespace(store=store, answer_chain=FakeAnswerChain())
    api.app.dependency_overrides[api.runtime_dep] = lambda: fake
    monkeypatch.setattr(state, "wait_for_runtime", lambda: fake)
    state._warmup_event.set()
    state._sessions.clear()
    state._day.update(key="", count=0)
    with TestClient(api.app) as client:
        yield client, store, tmp_path
    api.app.dependency_overrides.clear()
    db.reset_connections()
    auth_mod.reset_auth_throttle()


def _register(client, email, password="password123"):
    auth_mod.reset_auth_throttle()
    r = client.post(
        "/auth/register",
        json={"email": email, "password": password, "invite_code": "test-invite"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    return {"Authorization": f"Bearer {body['token']}"}, body["user"]["id"]


def test_cross_user_isolation_and_shared_seed(env):
    client, _, _ = env
    seed, _ = db.create_document(
        filename="sample.pdf",
        sha256="seed-sha",
        ext=".pdf",
        size_bytes=10,
        parser="local",
        status="ready",
        n_chunks=5,
        doc_id="doc-seed",
        is_seed=True,
    )
    alice_hdrs, alice_id = _register(client, "alice@example.com")
    bob_hdrs, bob_id = _register(client, "bob@example.com")

    # Alice uploads a file
    up_a = client.post(
        "/documents",
        headers=alice_hdrs,
        files={"files": ("secret.txt", b"alice-only-content", "text/plain")},
    )
    assert up_a.status_code == 200
    alice_doc_id = up_a.json()[0]["id"]
    assert up_a.json()[0]["sample"] is False

    # Bob uploads the exact same file bytes -> gets his own doc row (no global sha conflict)
    up_b = client.post(
        "/documents",
        headers=bob_hdrs,
        files={"files": ("secret.txt", b"alice-only-content", "text/plain")},
    )
    assert up_b.status_code == 200
    bob_doc_id = up_b.json()[0]["id"]
    assert bob_doc_id != alice_doc_id

    # Listing only shows own + shared seed
    alice_ids = {d["id"] for d in client.get("/documents", headers=alice_hdrs).json()}
    bob_ids = {d["id"] for d in client.get("/documents", headers=bob_hdrs).json()}
    assert alice_ids == {seed["id"], alice_doc_id}
    assert bob_ids == {seed["id"], bob_doc_id}

    # Bob cannot access or mutate Alice's document -> 404
    assert client.delete(f"/documents/{alice_doc_id}", headers=bob_hdrs).status_code == 404
    assert client.post(f"/documents/{alice_doc_id}/retry", headers=bob_hdrs).status_code == 404
    assert client.get(f"/documents/{alice_doc_id}/markdown", headers=bob_hdrs).status_code == 404
    assert (
        client.post(
            f"/documents/{alice_doc_id}/reparse",
            headers=bob_hdrs,
            json={"backend": "markitdown"},
        ).status_code
        == 404
    )

    # Shared seed doc is read-only -> 403 sample_locked
    for method, path, kwargs in [
        ("delete", f"/documents/{seed['id']}", {}),
        ("post", f"/documents/{seed['id']}/retry", {}),
        ("post", f"/documents/{seed['id']}/reparse", {"json": {"backend": "markitdown"}}),
    ]:
        r = getattr(client, method)(path, headers=alice_hdrs, **kwargs)
        assert r.status_code == 403
        assert r.json()["code"] == "sample_locked"


def test_retrieval_and_stats_scoped_per_user(env):
    client, store, _ = env
    alice_hdrs, alice_id = _register(client, "alice@example.com")
    bob_hdrs, bob_id = _register(client, "bob@example.com")

    db.create_document(
        filename="alice.txt",
        sha256="sha-a",
        ext=".txt",
        size_bytes=10,
        parser="local",
        status="ready",
        n_chunks=3,
        doc_id="doc-alice",
        owner_id=alice_id,
    )
    db.create_document(
        filename="bob.txt",
        sha256="sha-b",
        ext=".txt",
        size_bytes=10,
        parser="local",
        status="ready",
        n_chunks=7,
        doc_id="doc-bob",
        owner_id=bob_id,
    )

    # Stats scoped to each user
    st_a = client.get("/stats", headers=alice_hdrs).json()
    st_b = client.get("/stats", headers=bob_hdrs).json()
    assert st_a["documents_ready"] == 1
    assert st_a["chunks"] == 3
    assert st_b["documents_ready"] == 1
    assert st_b["chunks"] == 7

    # Chat retrieval filters to Alice's visible ready docs only
    r = client.post(
        "/chat",
        headers=alice_hdrs,
        json={"question": "secret?", "history": [], "k": 4},
    )
    assert r.status_code == 200
    assert store.last_filter == {"doc_id": {"$in": ["doc-alice"]}}

    # User with zero ready docs skips Chroma query altogether
    charlie_hdrs, _ = _register(client, "charlie@example.com")
    calls_before = store.calls
    r = client.post(
        "/chat",
        headers=charlie_hdrs,
        json={"question": "anything?", "history": [], "k": 4},
    )
    assert r.status_code == 200
    assert store.calls == calls_before


def test_free_upload_limit_is_per_user(env, monkeypatch):
    client, _, _ = env
    monkeypatch.setattr(config, "FREE_PROFILE", True)
    monkeypatch.setattr(config, "MAX_UPLOADED_DOCS", 1)
    alice_hdrs, _ = _register(client, "alice@example.com")
    bob_hdrs, _ = _register(client, "bob@example.com")

    assert (
        client.post(
            "/documents",
            headers=alice_hdrs,
            files={"files": ("a1.txt", b"one", "text/plain")},
        ).status_code
        == 200
    )
    # Alice's 2nd upload hits cap
    second = client.post(
        "/documents",
        headers=alice_hdrs,
        files={"files": ("a2.txt", b"two", "text/plain")},
    )
    assert second.status_code == 413
    assert second.json()["code"] == "upload_limit"

    # Bob still has his own slot
    bob_first = client.post(
        "/documents",
        headers=bob_hdrs,
        files={"files": ("b1.txt", b"three", "text/plain")},
    )
    assert bob_first.status_code == 200


def test_legacy_db_migration_marks_existing_rows_shared(tmp_path, monkeypatch):
    db.reset_connections()
    db_path = tmp_path / "legacy.db"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    # Simulate a pre-accounts database (schema_version = 12, no owner_id column)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE schema_version (version INTEGER PRIMARY KEY)"
        )
        conn.execute(
            """CREATE TABLE documents (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                ext TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                parser TEXT NOT NULL,
                status TEXT NOT NULL,
                error TEXT,
                n_pages INTEGER,
                n_chunks INTEGER,
                is_seed INTEGER NOT NULL DEFAULT 0,
                uploaded_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        conn.execute(
            "CREATE UNIQUE INDEX documents_sha256_active ON documents(sha256) WHERE status != 'deleted'"
        )
        for v in range(1, 13):
            conn.execute("INSERT INTO schema_version(version) VALUES (?)", (v,))
        conn.execute(
            """INSERT INTO documents(id, filename, sha256, ext, size_bytes, parser, status, is_seed, uploaded_at, updated_at)
               VALUES ('legacy-1', 'old.pdf', 'abc123', '.pdf', 50, 'local', 'ready', 0, '2026-01-01', '2026-01-01')"""
        )

    rows = db.list_documents(owner_id="user-1")
    assert len(rows) == 1
    assert rows[0]["id"] == "legacy-1"
    assert rows[0]["owner_id"] is None
    assert docs_api.to_out(rows[0]).sample is True
    db.reset_connections()
