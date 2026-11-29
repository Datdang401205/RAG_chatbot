from langchain_chroma import Chroma
from langchain_core.documents import Document

from src import ingest


def _patch_ingest(monkeypatch, tmp_path, fake_embeddings):
    data_dir = tmp_path / "papers"
    persist_dir = tmp_path / "chroma"
    data_dir.mkdir()
    monkeypatch.setattr(ingest, "DATA_DIR", data_dir)
    monkeypatch.setattr(ingest, "PERSIST_DIR", persist_dir)
    monkeypatch.setattr(ingest, "get_embeddings", lambda: fake_embeddings)
    return data_dir, persist_dir


def _store(persist_dir, fake_embeddings):
    return Chroma(
        collection_name=ingest.COLLECTION_NAME,
        persist_directory=str(persist_dir),
        embedding_function=fake_embeddings,
    )


def test_chunk_id_is_deterministic():
    first = Document(page_content="hello", metadata={"source": "a.md"})
    same = Document(page_content="hello", metadata={"source": "a.md"})
    other = Document(page_content="hello", metadata={"source": "b.md"})
    assert ingest._chunk_id(first, 0) == ingest._chunk_id(same, 0)
    assert ingest._chunk_id(first, 0) != ingest._chunk_id(same, 1)
    assert ingest._chunk_id(first, 0) != ingest._chunk_id(other, 0)


def test_reingest_skips_unchanged_chunks(monkeypatch, tmp_path, fake_embeddings):
    data_dir, persist_dir = _patch_ingest(monkeypatch, tmp_path, fake_embeddings)
    (data_dir / "doc.md").write_text("Alpha content.", encoding="utf-8")

    first = ingest.ingest()
    second = ingest.ingest()

    assert first["chunks"] > 0
    assert second["chunks"] == 0
    assert second["skipped"] == 1
    store = _store(persist_dir, fake_embeddings)
    assert store._collection.count() == first["chunks"]


def test_changed_file_replaces_old_chunks(monkeypatch, tmp_path, fake_embeddings):
    data_dir, persist_dir = _patch_ingest(monkeypatch, tmp_path, fake_embeddings)
    path = data_dir / "doc.md"
    path.write_text("Alpha content.", encoding="utf-8")
    ingest.ingest()

    path.write_text("Beta content.", encoding="utf-8")
    summary = ingest.ingest()

    assert summary["chunks"] > 0
    store = _store(persist_dir, fake_embeddings)
    data = store.get(where={"source": "doc.md"}, include=["documents"])
    texts = data.get("documents") or []
    assert texts
    assert all("Beta" in text for text in texts)
    assert all("Alpha" not in text for text in texts)


def test_source_metadata_is_filename_only(monkeypatch, tmp_path, fake_embeddings):
    data_dir, persist_dir = _patch_ingest(monkeypatch, tmp_path, fake_embeddings)
    nested = data_dir / "sub"
    nested.mkdir()
    (nested / "doc.md").write_text("Nested content.", encoding="utf-8")

    ingest.ingest()

    store = _store(persist_dir, fake_embeddings)
    metadatas = store.get(include=["metadatas"]).get("metadatas") or []
    assert metadatas
    assert {metadata.get("source") for metadata in metadatas} == {"doc.md"}
