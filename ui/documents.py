import html
from pathlib import Path

import streamlit as st

from src import db, ingest, upload
from src.config import LLAMA_CLOUD_API_KEY, MAX_PARSE_PAGES, PARSE_EXTS
from src.markdown import read_markdown, truncate
from ui import common

UPLOAD_TYPES = ["pdf", "docx", "pptx", "xlsx", "md", "txt"]
ACTIVE = ("uploaded", "parsing", "embedding")


def _flash() -> None:
    message = common.pop_state("documents_flash")
    if message:
        st.success(message)


def _chip(row: dict) -> None:
    status = row["status"]
    doc_id = html.escape(str(row["id"]), quote=True)
    st.markdown(
        f'<span class="cite-chip" title="doc_id: {doc_id}">'
        f"{html.escape(row['filename'])} · {status}</span>",
        unsafe_allow_html=True,
    )


@st.fragment(run_every=2)
def _live_status() -> None:
    rows = db.list_documents()
    visible = [row for row in rows if row["status"] in ACTIVE + ("failed",)]
    for row in visible:
        _chip(row)
    if not any(row["status"] in ACTIVE for row in rows):
        st.rerun()


def _status_snapshot() -> None:
    rows = db.list_documents()
    visible = [row for row in rows if row["status"] in ACTIVE + ("failed",)]
    if not visible:
        st.caption("No active ingest jobs.")
        return
    for row in visible:
        _chip(row)


def _ingest(reset: bool = False) -> None:
    progress = st.progress(0.0, text="Starting ingest...")
    with st.status("Ingesting documents", expanded=True) as status:
        try:
            def on_progress(done: int, total: int, name: str) -> None:
                progress.progress(
                    min(done / total, 1.0), text=f"{done}/{total} · {name}"
                )
                status.write(name)

            summary = ingest.ingest(reset=reset, on_progress=on_progress)
            upload.register_ingested_files()
            common.clear_caches()
            progress.progress(1.0, text="Done")
            status.update(label="Ingest complete", state="complete", expanded=False)
            st.session_state.documents_flash = (
                f"Files: {summary['files']} · chunks added: {summary['chunks']} · "
                f"skipped: {summary['skipped']} · parsed: {summary['parsed']} · "
                f"cached: {summary['cached']}"
            )
            st.rerun()
        except Exception as exc:
            status.update(label="Ingest failed", state="error")
            st.error(common.friendly_error(exc))


@st.dialog("Reset database")
def _confirm_reset() -> None:
    st.write(
        "This removes every vector from the collection and re-ingests all "
        "supported files in the data directory."
    )
    st.caption("Use this after changing EMBED_MODEL or to recover from a corrupt index.")
    if st.button("Reset and re-ingest", type="primary"):
        _ingest(reset=True)
    if st.button("Cancel"):
        st.rerun()


@st.dialog("Delete document")
def _confirm_delete(row: dict, store) -> None:
    st.write(f"Remove all chunks for **{row['filename']}**?")
    st.caption(f"doc_id = {row['id']} · {row['n_chunks'] or 0} chunks")
    if st.button("Delete", type="primary"):
        try:
            removed = upload.delete_document(row["id"], store)
            common.clear_caches()
            st.session_state.documents_flash = (
                f"Deleted {removed} chunks from {row['filename']}."
            )
            st.rerun()
        except Exception as exc:
            st.error(common.friendly_error(exc))
    if st.button("Cancel"):
        st.rerun()


def _add(uploaded, confirmed: bool) -> None:
    for file in uploaded:
        payload = file.getvalue()
        try:
            meta = upload.validate_upload(file.name, payload)
        except ValueError as exc:
            st.error(f"{file.name}: {exc}")
            continue
        path = upload.save_upload(meta, payload)
        row, created = db.create_document(
            filename=meta["filename"],
            sha256=meta["sha256"],
            ext=meta["ext"],
            size_bytes=meta["size_bytes"],
            parser="llamaparse" if meta["ext"] in PARSE_EXTS else "local",
        )
        if not created:
            st.info(f"{meta['filename']}: already uploaded ({row['status']}).")
            continue
        pages = upload.page_count(path, meta["ext"])
        db.set_status(row["id"], "uploaded", n_pages=pages or None, force=True)
        if meta["ext"] in PARSE_EXTS and pages > MAX_PARSE_PAGES:
            if not confirmed:
                db.set_status(
                    row["id"], "failed", "Confirm parsing above the page limit", force=True
                )
                continue
            upload.confirm_large(row["id"])
        upload.submit(row["id"])
    common.clear_caches()
    st.rerun()


def render(store, store_error: str | None) -> None:
    _flash()
    st.caption("Upload files and manage what is available to the chatbot.")

    if store_error:
        st.error(store_error)
        if st.button("Reset DB + re-ingest", type="primary"):
            _confirm_reset()
        return

    uploaded = st.file_uploader(
        "Upload documents", type=UPLOAD_TYPES, accept_multiple_files=True
    )
    needs_parse = any(
        Path(file.name).suffix.lower() in PARSE_EXTS for file in (uploaded or [])
    )
    if needs_parse and not LLAMA_CLOUD_API_KEY:
        st.warning(
            "LLAMA_CLOUD_API_KEY is missing. PDF/Office files need a cached parse "
            "or the job will fail with a clear error."
        )
    high_pages = [
        (file.name, upload.page_count_bytes(file.getvalue(), Path(file.name).suffix.lower()))
        for file in (uploaded or [])
        if Path(file.name).suffix.lower() in PARSE_EXTS
    ]
    high_pages = [(name, count) for name, count in high_pages if count > MAX_PARSE_PAGES]
    confirmed = bool(high_pages) and st.checkbox(
        f"Confirm parsing {len(high_pages)} file(s) above {MAX_PARSE_PAGES} pages"
    )

    if st.button("Add", type="primary", disabled=not uploaded):
        _add(uploaded, confirmed)

    st.divider()
    st.subheader("Ingest status")
    if db.stats()["active"]:
        _live_status()
    else:
        _status_snapshot()

    st.divider()
    rows = db.list_documents()
    if not rows:
        st.info("No documents yet. Upload files above.")
    else:
        st.dataframe(
            [
                {
                    "Filename": row["filename"],
                    "Type": row["ext"].lstrip(".").upper(),
                    "Size": f"{row['size_bytes'] / 1024:.1f} KB",
                    "Pages": row["n_pages"] or "—",
                    "Chunks": row["n_chunks"] or 0,
                    "Status": row["status"],
                    "Uploaded": row["uploaded_at"].replace("T", " ")[:16],
                }
                for row in rows
            ],
            **common.DATAFRAME_STRETCH,
            hide_index=True,
        )
        for row in rows:
            if row["status"] == "ready":
                with st.expander(f"Markdown · {row['filename']}", expanded=False):
                    text = read_markdown(row["id"])
                    if text is None:
                        st.caption("Markdown chưa sẵn sàng cho tài liệu này.")
                    else:
                        body, clipped = truncate(text)
                        st.code(body, language="markdown")
                        if clipped:
                            st.caption("Nội dung đã bị cắt bớt (200 kB).")
            name_col, retry_col, reingest_col, delete_col = st.columns([5, 1, 1, 1])
            name_col.caption(f"{row['filename']} · {row['status']}")
            if row["status"] == "failed" and retry_col.button(
                "Retry", key=f"retry_{row['id']}"
            ):
                upload.retry(row["id"])
                common.clear_caches()
                st.rerun()
            if row["status"] in ("ready", "failed") and reingest_col.button(
                "Re-ingest", key=f"reingest_{row['id']}"
            ):
                upload.reingest(row["id"], store)
                common.clear_caches()
                st.rerun()
            if delete_col.button("Delete", key=f"delete_{row['id']}"):
                _confirm_delete(row, store)

    st.divider()
    left, right = st.columns(2)
    if left.button("Re-ingest all", **common.BUTTON_STRETCH):
        _ingest()
    if right.button("Reset DB + re-ingest", **common.BUTTON_STRETCH):
        _confirm_reset()
