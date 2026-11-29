import hashlib
import json
import socket
import sys
import time
import types
from pathlib import Path

import pytest

from src import config, db, parser, upload


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("network access attempted in an offline test")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


class BoomConverter:
    def __init__(self, *args, **kwargs):
        raise AssertionError("MarkItDown was called")


class FakeConverter:
    def __init__(self, text="local markdown", delay=0.0):
        self.text = text
        self.delay = delay

    def convert_local(self, path):
        time.sleep(self.delay)
        return types.SimpleNamespace(markdown=self.text, text_content=None)


def _create(temp_storage, name: str, payload: bytes, backend: str) -> str:
    meta = upload.validate_upload(name, payload)
    upload.save_upload(meta, payload)
    row, _ = db.create_document(
        meta["filename"],
        meta["sha256"],
        meta["ext"],
        meta["size_bytes"],
        backend,
    )
    return row["id"]


def _fake_ingest(existing):
    def wrapped(doc_id, **kwargs):
        row = db.get_document(doc_id)
        if row["ext"] == ".md":
            return {"chunks": 1, "pages": 1, "parser": "local", "parser_note": None}
        return existing(doc_id, **kwargs)

    return wrapped


def test_urls_and_user_strings_are_rejected_before_conversion(monkeypatch):
    monkeypatch.setattr(parser, "_converter", BoomConverter)
    for value in ("https://example.com/a.pdf", "file:///C:/tmp/a.pdf"):
        with pytest.raises(parser.ConversionError, match="local file paths"):
            parser.convert(value, "markitdown")
    with pytest.raises(parser.ConversionError, match="not accepted"):
        parser.convert(Path("file:///C:/tmp/a.pdf"), "markitdown")


def test_disallowed_extensions_are_rejected(temp_storage, monkeypatch):
    monkeypatch.setattr(parser, "_converter", BoomConverter)
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    for ext in (".zip", ".mp3", ".jpg"):
        name = f"{hashlib.sha256(b'x').hexdigest()}{ext}"
        path = config.UPLOAD_DIR / name
        path.write_bytes(b"x")
        with pytest.raises(parser.ConversionError, match="Unsupported file type"):
            parser.convert(path, "markitdown")


def test_oversize_output_fails_document_and_worker_continues(temp_storage, monkeypatch):
    monkeypatch.setattr(parser, "CACHE_DIR", temp_storage / "cache")
    monkeypatch.setattr(config, "MARKDOWN_DIR", temp_storage / "markdown")
    monkeypatch.setattr(config, "CONVERT_MAX_CHARS", 10)
    monkeypatch.setattr(parser, "_converter", lambda: FakeConverter("x" * 100))
    monkeypatch.setattr(
        upload, "ingest_document", _fake_ingest(upload.ingest_document)
    )

    big = _create(temp_storage, "big.html", b"<p>hello</p>", "markitdown")
    good = _create(temp_storage, "good.md", b"plain", "local")

    first = upload.submit(big).result(timeout=30)
    second = upload.submit(good).result(timeout=30)

    assert "too large" in first["error"]
    assert db.get_document(big)["status"] == "failed"
    assert "too large" in db.get_document(big)["error"]
    assert second["chunks"] == 1
    assert db.get_document(good)["status"] == "ready"


def test_timeout_fails_document_and_worker_continues(temp_storage, monkeypatch):
    monkeypatch.setattr(parser, "CACHE_DIR", temp_storage / "cache")
    monkeypatch.setattr(config, "MARKDOWN_DIR", temp_storage / "markdown")
    monkeypatch.setattr(config, "CONVERT_TIMEOUT_S", 0.05)
    monkeypatch.setattr(parser, "_converter", lambda: FakeConverter("ok", delay=0.4))
    monkeypatch.setattr(
        upload, "ingest_document", _fake_ingest(upload.ingest_document)
    )

    slow = _create(temp_storage, "slow.html", b"<p>hello</p>", "markitdown")
    good = _create(temp_storage, "good.md", b"plain", "local")

    first = upload.submit(slow).result(timeout=30)
    second = upload.submit(good).result(timeout=30)

    assert "timed out" in first["error"]
    assert db.get_document(slow)["status"] == "failed"
    assert second["chunks"] == 1
    assert db.get_document(good)["status"] == "ready"


@pytest.mark.parametrize(
    ("ext", "pages", "key", "expected"),
    [
        (".md", None, "key", "local"),
        (".txt", None, "key", "local"),
        (".docx", None, "", "markitdown"),
        (".pptx", None, "key", "markitdown"),
        (".xlsx", None, "key", "markitdown"),
        (".html", None, "key", "markitdown"),
        (".csv", None, "key", "markitdown"),
        (".json", None, "key", "markitdown"),
        (".xml", None, "key", "markitdown"),
        (".pdf", 4, "", "markitdown"),
        (".pdf", 4, "key", "llamaparse"),
        (".pdf", 51, "key", "markitdown"),
    ],
)
def test_auto_routing_picks_backend(monkeypatch, ext, pages, key, expected):
    monkeypatch.setattr(config, "PARSER_MODE", "auto")
    assert config.choose_backend(ext, pages, key) == expected


def test_llamaparse_failure_falls_back_and_records_reason(
    temp_storage, monkeypatch, fake_store
):
    monkeypatch.setattr(parser, "CACHE_DIR", temp_storage / "cache")
    monkeypatch.setattr(config, "MARKDOWN_DIR", temp_storage / "markdown")
    monkeypatch.setattr(config, "LLAMA_CLOUD_API_KEY", "test-key")
    monkeypatch.setattr(parser, "_converter", lambda: FakeConverter("468.9"))

    calls = {"parse": 0}

    class FakeParsing:
        def parse(self, **kwargs):
            calls["parse"] += 1
            raise RuntimeError("quota exceeded")

    class FakeFiles:
        def create(self, **kwargs):
            return types.SimpleNamespace(id="file-1")

    class FakeLlamaCloud:
        def __init__(self):
            self.files = FakeFiles()
            self.parsing = FakeParsing()

    module = types.ModuleType("llama_cloud")
    module.LlamaCloud = FakeLlamaCloud
    monkeypatch.setitem(sys.modules, "llama_cloud", module)
    monkeypatch.setattr("src.chain.get_vectorstore", lambda: fake_store)

    pdf = Path(__file__).resolve().parent / "data" / "vantara_annual_report_2025.pdf"
    doc_id = _create(temp_storage, "report.pdf", pdf.read_bytes(), "llamaparse")

    result = upload.submit(doc_id).result(timeout=60)
    row = db.get_document(doc_id)

    assert calls["parse"] == 1
    assert result["parser"] == "markitdown"
    assert "quota exceeded" in result["parser_note"]
    assert row["parser"] == "markitdown"
    assert "quota exceeded" in row["parser_note"]
    assert row["status"] == "ready"
    assert all(
        chunk["metadata"]["parser"] == "markitdown"
        for chunk in fake_store.chunks.values()
    )


def test_cached_conversion_makes_zero_converter_calls(temp_storage, monkeypatch):
    payload = b"fake docx bytes"
    meta = upload.validate_upload("cached.docx", payload)
    path = upload.save_upload(meta, payload)
    cache_dir = temp_storage / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(payload).hexdigest()
    (cache_dir / f"{digest}.markitdown.json").write_text(
        json.dumps(
            {
                "source": "cached.docx",
                "backend": "markitdown",
                "pages": [{"page": None, "markdown": "Cached markdown."}],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(parser, "CACHE_DIR", cache_dir)
    monkeypatch.setattr(parser, "_converter", BoomConverter)

    docs = parser.convert(path, "markitdown")

    assert [doc.page_content for doc in docs] == ["Cached markdown."]
    assert docs[0].metadata["parser"] == "markitdown"
