import hashlib
import json
import sys
import types

from langchain_core.documents import Document

from src import parser


def _cache_file(tmp_path, path, backend="llamaparse"):
    cache_dir = tmp_path / "cache"
    digest = hashlib.sha1(path.read_bytes()).hexdigest()
    return cache_dir / f"{digest}.{backend}.json"


def _no_llama(monkeypatch):
    class Boom:
        def __init__(self, *args, **kwargs):
            raise AssertionError("LlamaParse API was called on a cache hit")

    fake_module = types.ModuleType("llama_cloud")
    fake_module.LlamaCloud = Boom
    monkeypatch.setitem(sys.modules, "llama_cloud", fake_module)


def test_cache_hit_makes_zero_api_calls(monkeypatch, tmp_path):
    path = tmp_path / "report.pdf"
    path.write_bytes(b"%PDF-1.4 fake")
    cache = _cache_file(tmp_path, path)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(
        json.dumps(
            {
                "source": "report.pdf",
                "backend": "llamaparse",
                "pages": [{"page": 1, "markdown": "Cached page text."}],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(parser, "CACHE_DIR", cache.parent)
    _no_llama(monkeypatch)
    monkeypatch.setattr(parser, "LLAMA_CLOUD_API_KEY", "test-key")

    docs = parser.parse_to_documents(path)

    assert len(docs) == 1
    assert docs[0].page_content == "Cached page text."
    assert docs[0].metadata == {
        "source": "report.pdf",
        "page": 1,
        "parser": "llamaparse",
    }


def test_legacy_cache_is_renamed_without_reparsing(monkeypatch, tmp_path):
    path = tmp_path / "report.pdf"
    path.write_bytes(b"%PDF-1.4 cached")
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    digest = hashlib.sha1(path.read_bytes()).hexdigest()
    (cache_dir / f"{digest}.json").write_text(
        json.dumps(
            {"source": "report.pdf", "pages": [{"page": 2, "markdown": "Cached."}]}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(parser, "CACHE_DIR", cache_dir)
    _no_llama(monkeypatch)
    monkeypatch.setattr(parser, "LLAMA_CLOUD_API_KEY", "test-key")

    docs = parser.parse_to_documents(path)

    assert [doc.page_content for doc in docs] == ["Cached."]
    assert docs[0].metadata["parser"] == "llamaparse"
    assert not (cache_dir / f"{digest}.json").exists()
    assert (cache_dir / f"{digest}.llamaparse.json").exists()


def test_missing_api_key_falls_back_to_markitdown(monkeypatch, tmp_path):
    path = tmp_path / "report.pdf"
    path.write_bytes(b"%PDF-1.4 fake")
    monkeypatch.setattr(parser, "CACHE_DIR", tmp_path / "empty-cache")
    monkeypatch.setattr(parser, "LLAMA_CLOUD_API_KEY", "")

    def fake_markitdown(local_path, source, fallback_reason, allow_data_dir):
        assert fallback_reason == "LLAMA_CLOUD_API_KEY missing"
        return parser.ConvertedDocuments(
            [
                Document(
                    page_content="Local text.",
                    metadata={"source": path.name, "page": None, "parser": "markitdown"},
                )
            ],
            fallback_reason,
        )

    monkeypatch.setattr(parser, "_markitdown", fake_markitdown)

    docs = parser.parse_to_documents(path)

    assert docs[0].page_content == "Local text."
    assert docs[0].metadata["parser"] == "markitdown"
    assert docs.fallback_reason == "LLAMA_CLOUD_API_KEY missing"
