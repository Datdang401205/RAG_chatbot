import pytest

from backend import chat as chat_stream, documents as docs_api, errors, state
from backend.errors import ApiError
from src import config, db, parser


def test_free_profile_uses_temp_paths_and_markitdown(monkeypatch):
    monkeypatch.setattr(config, "FREE_PROFILE", True)
    monkeypatch.setattr(config, "PARSER_MODE", "markitdown")
    monkeypatch.setattr(config, "LLAMA_CLOUD_API_KEY", "")
    assert config.choose_backend(".pdf") == "markitdown"
    assert config.choose_backend(".md") == "local"
    assert config.choose_backend(".docx") == "markitdown"


def test_free_profile_rejects_llamaparse(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "FREE_PROFILE", True)
    path = tmp_path / "note.txt"
    path.write_text("hello", encoding="utf-8")
    with pytest.raises(Exception, match="LlamaParse"):
        parser.convert(path, "llamaparse")


def test_seed_documents_are_tracked_and_locked(temp_storage, monkeypatch):
    row, created = db.create_document(
        "sample.md", "seed-hash", ".md", 5, "local", status="ready", is_seed=True
    )
    assert created is True
    db.mark_seed(row["id"])
    assert db.seed_count() == 1
    assert db.count_uploads() == 0
    with pytest.raises(ApiError) as exc:
        docs_api.remove(row["id"], None)
    assert exc.value.code == "sample_locked"


def test_monthly_limit_blocks_after_budget(monkeypatch):
    monkeypatch.setattr(config, "FREE_PROFILE", True)
    monkeypatch.setenv("FREE_MONTHLY_CALL_BUDGET", "1")
    state._sessions.clear()
    state._ips.clear()
    state._day.update(key="", count=0)
    state._month.update(key="", count=0)
    assert state.reserve_call("s1", "127.0.0.1") == (True, None)
    allowed, code = state.reserve_call("s2", "127.0.0.2")
    assert allowed is False
    assert code == "monthly_limit"


def test_trial_quota_maps_to_friendly_error():
    class TrialError(Exception):
        status_code = 429

    assert (
        errors.provider_code(TrialError("trial limit reached"))
        == "trial_quota"
    )

    class RateLimitError(Exception):
        status_code = 429

    assert errors.provider_code(RateLimitError("too many requests")) == "provider_429"
