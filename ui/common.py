import inspect
import os
from pathlib import Path

import streamlit as st
from langchain_core.messages import AIMessage, HumanMessage

from src import chain, config, db, perf
from src.config import HISTORY_TURNS


def _stretch_kwargs(func) -> dict:
    try:
        parameters = inspect.signature(func).parameters
    except (TypeError, ValueError):
        parameters = {}
    if "width" in parameters:
        return {"width": "stretch"}
    return {"use_container_width": True}


BUTTON_STRETCH = _stretch_kwargs(st.button)
DOWNLOAD_STRETCH = _stretch_kwargs(st.download_button)
DATAFRAME_STRETCH = _stretch_kwargs(st.dataframe)

DONT_KNOW_MARKERS = (
    "i don't know",
    "i do not know",
    "don't know",
    "do not know",
)


@st.cache_resource(show_spinner="Loading vector store...")
def get_store():
    return chain.get_vectorstore()


@st.cache_resource(show_spinner="Loading answer chain...")
def get_chain():
    return chain.build_answer_chain()


@st.cache_resource(show_spinner=False)
def get_db():
    return db.connection()


@st.cache_resource(show_spinner="Loading embedding model...")
def warm_embeddings():
    return config.get_embeddings()


@st.cache_resource(show_spinner=False)
def reconcile_once(_store):
    from src import upload

    with perf.span("reconcile"):
        return upload.reconcile(_store)


def clear_caches() -> None:
    get_store.clear()
    get_chain.clear()
    reconcile_once.clear()


def get_state(key, default=None):
    return st.session_state[key] if key in st.session_state else default


def pop_state(key, default=None):
    if key not in st.session_state:
        return default
    value = st.session_state[key]
    del st.session_state[key]
    return value


def safe_store():
    try:
        return get_store(), None
    except Exception as exc:
        return None, friendly_error(exc)


def vector_count(store) -> int:
    if store is None:
        return 0
    try:
        return int(store._collection.count())
    except Exception:
        try:
            return len(store.get(include=[]).get("ids") or [])
        except Exception:
            return 0


def status_code(exc: Exception):
    return getattr(exc, "status_code", None) or getattr(
        getattr(exc, "response", None), "status_code", None
    )


def is_429(exc: Exception) -> bool:
    text = str(exc).lower()
    return (
        status_code(exc) == 429
        or "429" in text
        or "rate limit" in text
        or "too many requests" in text
    )


def friendly_error(exc: Exception) -> str:
    text = str(exc)
    lowered = text.lower()
    code = status_code(exc)
    if is_429(exc):
        return "Rate limit reached (429). Wait a moment and try again."
    if "embedding model changed" in lowered:
        return f"{text} Open Documents and run Reset DB + re-ingest."
    if (
        code in (401, 403, 404)
        or "api key" in lowered
        or "unauthorized" in lowered
        or "invalid api" in lowered
    ):
        return "Invalid or missing API key/model. Check COHERE_API_KEY and COHERE_MODEL in .env."
    if "connect" in lowered or "timeout" in lowered or "network" in lowered:
        return "Could not reach the Cohere API. Check your network and try again."
    return f"API error: {text}"


def call_limit() -> int:
    raw = os.getenv("LLM_CALL_LIMIT", "1000")
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return 1000


def build_history(messages: list[dict], turns: int = HISTORY_TURNS):
    prior = messages[:-1] if messages and messages[-1]["role"] == "user" else messages
    history = []
    for message in prior[-turns * 2 :]:
        cls = HumanMessage if message["role"] == "user" else AIMessage
        history.append(cls(content=message["content"]))
    return history


def retrieve(store, question: str, k: int):
    results = store.similarity_search_with_score(question, k=k)
    docs = [doc for doc, _ in results]
    sources = []
    for doc, distance in results:
        raw = float(distance)
        similarity = max(0.0, min(1.0, 1.0 - raw / 2.0))
        source = doc.metadata.get("source", "unknown")
        page = doc.metadata.get("page")
        sources.append(
            {
                "name": Path(source).name,
                "source": source,
                "doc_id": doc.metadata.get("doc_id", ""),
                "page": page,
                "score": similarity,
                "distance": raw,
                "text": doc.page_content,
            }
        )
    return sources, chain.format_docs(docs)


def is_dont_know(answer: str) -> bool:
    return any(marker in (answer or "").lower() for marker in DONT_KNOW_MARKERS)
