from datetime import datetime, timedelta, timezone

import pytest

from src import config, db


def test_schema_creates_all_tables_and_is_idempotent(temp_storage):
    db.init()
    first = db.version()
    db.init()
    with db.connection() as conn:
        names = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert first == len(db.MIGRATIONS) == db.version()
    assert {"schema_version", "documents"} <= names


def test_duplicate_sha256_returns_existing_row(temp_storage):
    args = dict(
        filename="a.md",
        sha256="abc",
        ext=".md",
        size_bytes=3,
        parser="local",
    )
    row, created = db.create_document(**args)
    same, created_again = db.create_document(**{**args, "filename": "b.md"})
    assert created is True
    assert created_again is False
    assert same["id"] == row["id"]
    assert same["filename"] == "a.md"


def test_status_transitions(temp_storage):
    row, _ = db.create_document(
        "a.txt", "hash", ".txt", 10, "local", status="uploaded"
    )
    doc_id = row["id"]
    with pytest.raises(ValueError):
        db.set_status(doc_id, "ready")
    for status in ("parsing", "embedding", "ready"):
        assert db.set_status(doc_id, status)["status"] == status
    assert db.set_status(doc_id, "failed", "boom")["error"] == "boom"
    assert db.set_status(doc_id, "deleted", force=True)["status"] == "deleted"
    assert db.stats()["documents"] == 0


def test_reconcile_fixes_stuck_and_ghost_rows(temp_storage, monkeypatch):
    row, _ = db.create_document(
        "a.txt", "hash-1", ".txt", 10, "local", status="ready"
    )
    conn = db.connection()
    stale = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat()
    with db.transaction(conn):
        conn.execute(
            "UPDATE documents SET status = 'parsing', updated_at = ? WHERE id = ?",
            (stale, row["id"]),
        )
    ghost, _ = db.create_document(
        "b.txt", "hash-2", ".txt", 10, "local", status="ready"
    )
    changed = db.reconcile(vector_ids=lambda row: [])
    errors = {item["id"]: item["error"] for item in changed}
    assert errors[row["id"]] == "interrupted"
    assert errors[ghost["id"]] == "missing vectors, re-ingest"
    assert all(item["status"] == "failed" for item in changed)
