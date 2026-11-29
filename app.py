"""Streamlit UI for the RAG chatbot."""

import streamlit as st

from src import db, perf
from src.config import COHERE_MODEL, EMBED_MODEL, require_api_key
from ui import chat, common, documents, evaluate

perf.start_run("script")

st.set_page_config(
    page_title="RAG Chatbot",
    page_icon="📚",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
<style>
.cite-chip {
  display: inline-block;
  padding: 0.12rem 0.5rem;
  margin: 0 0.35rem 0.35rem 0;
  border: 1px solid rgba(128, 128, 128, 0.35);
  border-radius: 999px;
  font-size: 0.78rem;
  white-space: nowrap;
  color: inherit;
}
.no-context {
  display: inline-block;
  padding: 0.1rem 0.5rem;
  border-radius: 999px;
  font-size: 0.72rem;
  color: #92400e;
  background: rgba(245, 158, 11, 0.15);
  border: 1px solid rgba(245, 158, 11, 0.35);
}
</style>
""",
    unsafe_allow_html=True,
)

DEFAULTS = {
    "messages": [],
    "feedback": {},
    "llm_calls": 0,
    "tokens_in": 0,
    "tokens_out": 0,
    "pending": None,
    "regenerate": False,
    "eval_results": [],
    "run_eval": False,
}
for key, value in DEFAULTS.items():
    if key not in st.session_state:
        st.session_state[key] = value

with perf.span("warmup"):
    common.warm_embeddings()

try:
    require_api_key()
    key_ok, key_err = True, ""
except Exception as exc:
    key_ok, key_err = False, str(exc)

with perf.span("store_setup"):
    with perf.span("store_open"):
        store, store_error = common.safe_store()
    if store is not None:
        try:
            common.reconcile_once(store)
        except Exception as exc:
            store_error = common.friendly_error(exc)
    try:
        with perf.span("db_stats"):
            counts = db.stats()
    except Exception as exc:
        counts = {"documents": 0, "ready": 0, "chunks": 0, "active": 0}
        store_error = store_error or f"Document database unavailable: {exc}"


def _chat_markdown() -> str:
    lines = ["# RAG Chatbot transcript", ""]
    for message in st.session_state.messages:
        role = "User" if message["role"] == "user" else "Assistant"
        lines.append(f"## {role}")
        lines.append(message["content"])
        sources = message.get("sources") or []
        if sources:
            lines.append("")
            lines.append("Sources:")
            for index, source in enumerate(sources, 1):
                page = (
                    f" p.{source['page']}"
                    if source.get("page") not in (None, "")
                    else ""
                )
                lines.append(
                    f"- [{index}] {source['name']}{page} · "
                    f"score {source['score']:.2f}"
                )
        lines.append("")
    return "\n".join(lines)


with st.sidebar:
    st.header("Overview")
    st.caption(f"Model: {COHERE_MODEL}")
    st.caption(f"Embeddings: {EMBED_MODEL}")
    st.caption(f"Vectors: {counts['chunks']:,}")
    st.caption(f"Documents: {counts['documents']}")

    st.divider()
    st.subheader("Retrieval")
    k = st.slider("Retriever k", min_value=1, max_value=8, value=4)
    threshold = st.slider(
        "Score threshold",
        min_value=0.0,
        max_value=1.0,
        value=0.5,
        step=0.05,
        help="Threshold for the 'no relevant context' badge.",
    )
    show_sources = st.toggle("Show sources", value=True)

    st.divider()
    st.subheader("Session usage")
    limit = common.call_limit()
    st.caption(f"LLM calls: {st.session_state.llm_calls} / {limit}")
    st.caption(
        f"Tokens: {st.session_state.tokens_in:,} in / "
        f"{st.session_state.tokens_out:,} out"
    )
    if st.session_state.llm_calls >= 0.8 * limit:
        st.warning(f"Approaching the configured LLM call limit ({limit}).")

    st.divider()
    left, right = st.columns(2)
    if left.button("Clear chat", **common.BUTTON_STRETCH):
        st.session_state.messages = []
        st.session_state.feedback = {}
        st.session_state.pending = None
        st.session_state.regenerate = False
        st.rerun()
    with right:
        st.download_button(
            "Export chat",
            data=_chat_markdown(),
            file_name="chat.md",
            mime="text/markdown",
            disabled=not st.session_state.messages,
            **common.DOWNLOAD_STRETCH,
        )

    if perf.enabled():
        with st.expander("Performance", expanded=False):
            perf.render()


def chat_page() -> None:
    with perf.span("tab.chat"):
        chat.render(
            store,
            store_error,
            key_ok,
            key_err,
            k,
            threshold,
            show_sources,
            counts,
        )


def documents_page() -> None:
    with perf.span("tab.documents"):
        documents.render(store, store_error)


def evaluate_page() -> None:
    with perf.span("tab.evaluate"):
        evaluate.render(store, store_error, key_ok, key_err, k)


page = st.navigation(
    [
        st.Page(chat_page, title="Chat"),
        st.Page(documents_page, title="Documents"),
        st.Page(evaluate_page, title="Evaluate"),
    ]
)
page.run()
