import hashlib
import os
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config as _config

for _key, _value in {
    "INVITE_CODE": "test-invite",
    "DATABASE_URL": "",
    "TOKEN_SECRET": "test-secret",
    "WEB_ORIGIN": "http://localhost:3000",
    "DISABLE_WARMUP": "1",
}.items():
    os.environ[_key] = _value


class FakeEmbeddings:
    """Deterministic local embeddings so tests never load a model or call an API."""

    def _vector(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        return [byte / 255.0 for byte in digest[:16]]

    def embed_documents(self, texts):
        return [self._vector(text) for text in texts]

    def embed_query(self, text):
        return self._vector(text)


class FakeCollection:
    def __init__(self, store):
        self.store = store

    def count(self):
        return len(self.store.chunks)

    def update(self, ids, metadatas):
        for chunk_id, metadata in zip(ids, metadatas):
            self.store.chunks[chunk_id]["metadata"] = dict(metadata)


class FakeStore:
    def __init__(self):
        self.chunks: dict[str, dict] = {}
        self.deleted: list[str] = []

    def add_documents(self, documents, ids):
        for chunk, chunk_id in zip(documents, ids):
            self.chunks[chunk_id] = {
                "document": chunk.page_content,
                "metadata": dict(chunk.metadata),
            }

    def get(self, where=None, include=None):
        rows = []
        for chunk_id, payload in self.chunks.items():
            metadata = payload["metadata"]
            if where and any(metadata.get(key) != value for key, value in where.items()):
                continue
            item = {"id": chunk_id}
            if include is None or "documents" in (include or []):
                item["document"] = payload["document"]
            if include is None or "metadatas" in (include or []):
                item["metadata"] = dict(metadata)
            rows.append(item)
        return {
            "ids": [row["id"] for row in rows],
            "documents": [row.get("document", "") for row in rows],
            "metadatas": [row.get("metadata", {}) for row in rows],
        }

    def delete(self, ids=None, where=None):
        target = set(ids or [])
        if where:
            target.update(
                item["id"]
                for item in self.get(where=where, include=[]).get("ids") or []
            )
        for chunk_id in target:
            self.chunks.pop(chunk_id, None)
            self.deleted.append(chunk_id)

    @property
    def _collection(self):
        return FakeCollection(self)


@pytest.fixture
def fake_embeddings():
    return FakeEmbeddings()


@pytest.fixture
def fake_store():
    return FakeStore()


@pytest.fixture
def temp_storage(monkeypatch, tmp_path):
    from src import config, db

    storage = tmp_path / "storage"
    monkeypatch.setattr(config, "DB_PATH", storage / "app.db")
    monkeypatch.setattr(config, "UPLOAD_DIR", storage / "uploads")
    monkeypatch.setattr(config, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    db.reset_connections()
    yield storage
    db.reset_connections()


def _chroma_count() -> int:
    from src import config

    database = Path(config.PERSIST_DIR) / "chroma.sqlite3"
    if not database.exists():
        return 0
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0])


@pytest.fixture(scope="session", autouse=True)
def production_chroma_guard():
    before = _chroma_count()
    yield
    assert _chroma_count() == before
