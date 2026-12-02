import pytest

from src import config, db, migrate, upload


def test_upload_validation_rejects_bad_inputs(temp_storage):
    with pytest.raises(ValueError, match="Invalid filename"):
        upload.validate_upload("../../evil.pdf", b"data")
    with pytest.raises(ValueError, match="Unsupported"):
        upload.validate_upload("evil.exe", b"data")
    with pytest.raises(ValueError, match="Empty"):
        upload.validate_upload("empty.md", b"")
    with pytest.raises(ValueError, match="exceeds"):
        upload.validate_upload("big.txt", b"x" * 101, max_mb=0)

    meta = upload.validate_upload("notes.md", b"secret phrase")
    assert meta["ext"] == ".md"
    assert meta["sha256"]


def test_double_upload_returns_existing_row(temp_storage):
    meta = upload.validate_upload("notes.md", b"secret phrase")
    first, created = db.create_document(
        meta["filename"], meta["sha256"], meta["ext"], meta["size_bytes"], "local"
    )
    second, created_again = db.create_document(
        meta["filename"], meta["sha256"], meta["ext"], meta["size_bytes"], "local"
    )
    assert created and not created_again
    assert first["id"] == second["id"]


def test_delete_removes_vectors_then_keeps_shared_file(temp_storage, monkeypatch, fake_store):
    payload = b"shared content"
    meta = upload.validate_upload("one.md", payload)
    path = upload.save_upload(meta, payload)
    row, _ = db.create_document(
        meta["filename"], meta["sha256"], meta["ext"], meta["size_bytes"], "local"
    )
    fake_store.add_documents(
        [type("Doc", (), {"page_content": "x", "metadata": {"doc_id": row["id"]}})()],
        ["chunk-1"],
    )
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO documents (id, filename, sha256, ext, size_bytes, status, "
            "error, n_pages, n_chunks, parser, uploaded_at, updated_at, owner_id) "
            "VALUES (?, ?, ?, ?, ?, 'ready', NULL, 1, 1, 'local', "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'user-2')",
            ("second", "two.md", meta["sha256"], ".md", len(payload)),
        )

    assert upload.delete_document(row["id"], fake_store) == 1
    assert fake_store.deleted == ["chunk-1"]
    assert path.is_file()
    assert db.get_document(row["id"])["status"] == "deleted"

    assert upload.delete_document("second", fake_store) == 0
    assert not path.exists()
    assert db.get_document("second")["status"] == "deleted"


def test_worker_failed_parse_does_not_block_next_job(temp_storage, monkeypatch):
    monkeypatch.setattr(upload, "has_cache", lambda path, backend: False)
    monkeypatch.setattr(config, "LLAMA_CLOUD_API_KEY", "test-key")
    monkeypatch.setattr(config, "MAX_PARSE_PAGES", 1)
    calls = []

    def fail_first(doc_id, on_status=None, backend=None, pages=None):
        row = db.get_document(doc_id)
        calls.append(row["filename"])
        if row["filename"] == "bad.md":
            raise RuntimeError("parse failed")
        return {"chunks": 2, "pages": 1, "parser": "local", "parser_note": None}

    monkeypatch.setattr(upload, "ingest_document", fail_first)
    rows = []
    for name in ("bad.md", "good.md"):
        meta = upload.validate_upload(name, name.encode())
        upload.save_upload(meta, name.encode())
        row, _ = db.create_document(
            meta["filename"], meta["sha256"], meta["ext"], meta["size_bytes"], "local"
        )
        rows.append(row["id"])

    results = [upload.submit(doc_id).result(timeout=30) for doc_id in rows]
    assert results[0]["error"] == "parse failed"
    assert results[1]["chunks"] == 2 and results[1]["pages"] == 1
    assert db.get_document(rows[0])["status"] == "failed"
    assert "parse failed" in db.get_document(rows[0])["error"]
    assert db.get_document(rows[1])["status"] == "ready"
    assert calls == ["bad.md", "good.md"]


def test_migration_registers_files_without_reembedding(temp_storage, monkeypatch, fake_store, fake_embeddings):
    papers = temp_storage.parent / "papers"
    papers.mkdir(parents=True, exist_ok=True)
    (papers / "doc.md").write_text("Alpha content", encoding="utf-8")
    fake_store.add_documents(
        [
            type(
                "Doc",
                (),
                {
                    "page_content": "Alpha content",
                    "metadata": {"source": "doc.md"},
                },
            )()
        ],
        ["chunk-1"],
    )
    monkeypatch.setattr(migrate, "_list_files", lambda: [papers / "doc.md"])

    first = migrate.run(store=fake_store, backup=False)
    second = migrate.run(store=fake_store, backup=False)

    rows = db.list_documents()
    assert first["created"] == 1 and first["chunks"] == 1
    assert second["duplicates"] == 1 and second["created"] == 0
    assert len(rows) == 1
    assert rows[0]["status"] == "ready"
    assert rows[0]["n_chunks"] == 1
    assert (config.UPLOAD_DIR / f"{rows[0]['sha256']}.md").is_file()
    assert fake_store.chunks["chunk-1"]["metadata"]["doc_id"] == rows[0]["id"]


def test_startup_reconcile_marks_fresh_inflight_jobs_interrupted(temp_storage, fake_store):
    parsing_row, _ = db.create_document("a.docx", "sha-a", ".docx", 10, "markitdown", status="parsing")
    uploaded_row, _ = db.create_document("b.docx", "sha-b", ".docx", 10, "markitdown", status="uploaded")

    # Default reconcile does not interrupt fresh in-flight jobs
    assert upload.reconcile(fake_store) == []
    assert db.get_document(parsing_row["id"])["status"] == "parsing"
    assert db.get_document(uploaded_row["id"])["status"] == "uploaded"

    # Startup reconcile (stale_minutes=0) marks all orphaned in-flight jobs interrupted
    changed = upload.reconcile(fake_store, stale_minutes=0)
    assert {r["id"] for r in changed} == {parsing_row["id"], uploaded_row["id"]}
    assert db.get_document(parsing_row["id"])["status"] == "failed"
    assert db.get_document(parsing_row["id"])["error"] == "interrupted"
    assert db.get_document(uploaded_row["id"])["status"] == "failed"
    assert db.get_document(uploaded_row["id"])["error"] == "interrupted"
