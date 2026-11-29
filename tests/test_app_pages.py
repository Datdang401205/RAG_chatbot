from pathlib import Path

from streamlit.testing.v1 import AppTest

from src import chain
from ui import common

ROOT = Path(__file__).resolve().parent.parent


def _chat_page():
    import streamlit as st

    from ui import chat

    for key, value in {
        "messages": [],
        "feedback": {},
        "llm_calls": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "pending": None,
        "regenerate": False,
    }.items():
        if key not in st.session_state:
            st.session_state[key] = value
    chat.render(None, None, True, "", 4, 0.5, True, {"ready": 0})


def _documents_page():
    from ui import documents

    documents.render(None, None)


def _evaluate_page():
    from ui import evaluate

    evaluate.render(None, None, True, "", 4)


def test_pages_render_with_empty_db(temp_storage, monkeypatch, fake_store):
    monkeypatch.setattr(common, "warm_embeddings", lambda: None)
    monkeypatch.setattr(chain, "get_vectorstore", lambda *args, **kwargs: fake_store)
    monkeypatch.setattr(common, "reconcile_once", lambda store: [])

    for page in (_chat_page, _documents_page, _evaluate_page):
        at = AppTest.from_function(page).run()
        assert not at.exception, [str(exc.value) for exc in at.exception]

    documents_test = AppTest.from_function(_documents_page).run()
    assert documents_test.get("file_uploader")
