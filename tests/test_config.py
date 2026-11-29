import importlib
from pathlib import Path
from unittest import mock

import pytest

import src.config as config


def test_env_path_points_to_project_env():
    assert config.ENV_PATH == config.BASE_DIR / ".env"
    assert config.ENV_PATH.name == ".env"


def test_load_dotenv_uses_env_path(monkeypatch):
    calls = []

    def fake_load(path, override=False):
        calls.append((Path(path), override))

    monkeypatch.setenv("COHERE_API_KEY", "  'test-key'  ")
    with mock.patch("dotenv.load_dotenv", side_effect=fake_load):
        reloaded = importlib.reload(config)
        assert calls == [(reloaded.ENV_PATH, True)]
        assert reloaded.require_api_key() == "test-key"
    importlib.reload(config)


def test_empty_key_raises_clear_error(monkeypatch):
    monkeypatch.setenv("COHERE_API_KEY", "   ")
    with pytest.raises(RuntimeError, match="COHERE_API_KEY"):
        config.require_api_key()
