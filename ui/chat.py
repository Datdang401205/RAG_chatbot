import html
import time
import uuid

import streamlit as st

from ui import common

SUGGESTIONS = [
    "Who is the CISO?",
    "How many days of annual leave do employees get?",
    "Which plan has the Pilot AI assistant, and what is its price with annual billing?",
    "What is the API rate limit for Enterprise?",
    "How fast must we respond to a SEV-1 incident?",
    "Who is the CTO of Zentora Labs?",
]


def _welcome(available: bool) -> None:
    with st.container(border=True):
        st.markdown("#### Ask your documents")
        st.caption(
            "Get answers grounded in your ingested files, with citations and source chunks."
        )
        if not available:
            return
        st.caption("Suggested questions")
        cols = st.columns(3)
        for index, question in enumerate(SUGGESTIONS):
            if cols[index % 3].button(
                question, key=f"sugg_{index}", **common.BUTTON_STRETCH
            ):
                st.session_state.pending = question
                st.rerun()


def _render_meta(message: dict, threshold: float, show_sources: bool) -> None:
    sources = message.get("sources") or []
    top_score = sources[0]["score"] if sources else 0.0
    if common.is_dont_know(message.get("content", "")) and top_score < threshold:
        st.markdown(
            '<span class="no-context">no relevant context</span>',
            unsafe_allow_html=True,
        )
    if show_sources and sources:
        chips = []
        for index, source in enumerate(sources, 1):
            label = f"[{index}] {html.escape(source['name'])}"
            if source.get("page") not in (None, ""):
                label += f" p.{html.escape(str(source['page']))}"
            doc_id = html.escape(str(source.get("doc_id") or ""), quote=True)
            chips.append(
                f'<span class="cite-chip" title="doc_id: {doc_id}">{label}</span>'
            )
        st.markdown(" ".join(chips), unsafe_allow_html=True)
        with st.expander(f"Sources ({len(sources)})"):
            for index, source in enumerate(sources, 1):
                page = (
                    f" · p.{source['page']}"
                    if source.get("page") not in (None, "")
                    else ""
                )
                st.markdown(
                    f"**[{index}] {html.escape(source['name'])}**{page} · "
                    f"score {source['score']:.2f}"
                )
                st.caption(
                    f"doc_id: {source.get('doc_id') or '—'}",
                    help="Chroma chunk doc_id",
                )
                text = source.get("text", "")
                st.caption(text[:300] + ("..." if len(text) > 300 else ""))
    latency = message.get("latency")
    if latency is not None:
        usage = message.get("usage") or {}
        tokens_in = usage.get("input_tokens")
        tokens_out = usage.get("output_tokens")
        if tokens_in is None and tokens_out is None:
            st.caption(f"Latency: {latency:.2f}s")
        else:
            st.caption(
                f"Latency: {latency:.2f}s | Tokens: {tokens_in or 0} in / "
                f"{tokens_out or 0} out"
            )


def _render_controls(message: dict, interactive: bool) -> None:
    message_id = message.get("id") or uuid.uuid4().hex
    cols = st.columns([1, 1, 5])
    with cols[0]:
        value = st.feedback("thumbs", key=f"fb_{message_id}")
        if value is not None:
            st.session_state.feedback[message_id] = value
    if interactive:
        with cols[1]:
            if st.button("Regenerate", key=f"regen_{message_id}"):
                st.session_state.regenerate = True
                st.rerun()


def _render_history(threshold: float, show_sources: bool, interactive: bool) -> None:
    messages = st.session_state.messages
    for index, message in enumerate(messages):
        with st.chat_message(message["role"]):
            if message.get("error"):
                st.error(message["content"])
                continue
            st.markdown(message["content"])
            if message["role"] != "assistant":
                continue
            _render_meta(message, threshold, show_sources)
            _render_controls(
                message, interactive and index == len(messages) - 1
            )


def _consume_prompt():
    prompt = common.pop_state("pending")
    append_user = True
    regenerate = common.pop_state("regenerate", False)
    if prompt is None and regenerate:
        messages = st.session_state.messages
        if messages and messages[-1]["role"] == "assistant":
            messages.pop()
        if messages and messages[-1]["role"] == "user":
            prompt = messages[-1]["content"]
            append_user = False
    return prompt, append_user


def _error_message(text: str) -> dict:
    return {
        "role": "assistant",
        "content": f"Error: {text}",
        "sources": [],
        "latency": None,
        "usage": {},
        "id": uuid.uuid4().hex,
        "error": True,
        "no_context": False,
    }


def _answer(store, prompt: str, k: int, threshold: float) -> dict:
    try:
        answer_chain = common.get_chain()
    except Exception as exc:
        text = common.friendly_error(exc)
        st.error(text)
        return _error_message(text)

    history = common.build_history(st.session_state.messages)
    try:
        sources, context = common.retrieve(store, prompt, k)
    except Exception as exc:
        text = common.friendly_error(exc)
        st.error(text)
        return _error_message(text)

    usage: dict = {}
    parts: list[str] = []
    state = {"yielded": False}

    def stream():
        payload = {
            "context": context,
            "chat_history": history,
            "question": prompt,
        }
        for attempt in range(4):
            st.session_state.llm_calls += 1
            try:
                for chunk in answer_chain.stream(payload):
                    if getattr(chunk, "usage_metadata", None):
                        usage.update(chunk.usage_metadata)
                    if chunk.content:
                        state["yielded"] = True
                        parts.append(chunk.content)
                        yield chunk.content
                return
            except Exception as exc:
                if state["yielded"] or not common.is_429(exc) or attempt == 3:
                    raise
                time.sleep(2**attempt)

    start = time.perf_counter()
    try:
        result = st.write_stream(stream())
    except Exception as exc:
        text = common.friendly_error(exc)
        st.error(text)
        return _error_message(text)

    latency = time.perf_counter() - start
    answer = result if isinstance(result, str) else "".join(parts)
    st.session_state.tokens_in += int(usage.get("input_tokens") or 0)
    st.session_state.tokens_out += int(usage.get("output_tokens") or 0)
    top_score = sources[0]["score"] if sources else 0.0
    return {
        "role": "assistant",
        "content": answer,
        "sources": sources,
        "latency": latency,
        "usage": usage,
        "id": uuid.uuid4().hex,
        "no_context": common.is_dont_know(answer) and top_score < threshold,
    }


def _generate(
    store,
    prompt: str,
    append_user: bool,
    k: int,
    threshold: float,
    show_sources: bool,
) -> None:
    if append_user:
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
    with st.chat_message("assistant"):
        message = _answer(store, prompt, k, threshold)
        if not message.get("error"):
            _render_meta(message, threshold, show_sources)
            _render_controls(message, True)
    st.session_state.messages.append(message)


def render(
    store,
    store_error: str | None,
    key_ok: bool,
    key_err: str,
    k: int,
    threshold: float,
    show_sources: bool,
    counts: dict | None = None,
) -> None:
    if store_error:
        st.error(store_error)
        _render_history(threshold, show_sources, False)
        return

    docs = (counts or {}).get("ready", 0)
    prompt, append_user = _consume_prompt()
    available = key_ok and docs > 0 and store is not None

    if available and prompt is None:
        prompt = st.chat_input("Ask a question about your documents...")
        append_user = True

    if not st.session_state.messages and prompt is None:
        _welcome(available)

    _render_history(threshold, show_sources, available)

    if not key_ok:
        st.error(
            f"{key_err}. Fix: copy .env.example to .env and set COHERE_API_KEY."
        )
        return
    if docs == 0:
        st.info(
            "No ready documents. Open the Documents tab to upload a file or "
            "re-ingest an existing one."
        )
        return

    if prompt:
        _generate(store, prompt, append_user, k, threshold, show_sources)
