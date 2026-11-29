import pytest

from src import chain


class FakeCollection:
    def __init__(self, metadata):
        self.metadata = metadata


class FakeStore:
    def __init__(self, metadata):
        self._collection = FakeCollection(metadata)


def test_changed_embed_model_raises_reset_error(monkeypatch):
    monkeypatch.setattr(chain, "EMBED_MODEL", "BAAI/bge-small-en-v1.5")
    store = FakeStore({"embed_model": "some-other-model"})

    with pytest.raises(RuntimeError, match=r"run `python -m src\.ingest --reset`"):
        chain.ensure_embed_model(store)


def test_same_embed_model_passes(monkeypatch):
    monkeypatch.setattr(chain, "EMBED_MODEL", "BAAI/bge-small-en-v1.5")
    chain.ensure_embed_model(FakeStore({"embed_model": "BAAI/bge-small-en-v1.5"}))
