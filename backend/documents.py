from fastapi import UploadFile
from src import config, db, upload
from src.markdown import download_name, markdown_path, read_markdown, truncate

from backend.errors import ApiError
from backend.schemas import DocumentOut, MarkdownOut


def to_out(row: dict) -> DocumentOut:
    return DocumentOut(
        id=row["id"],
        filename=row["filename"],
        ext=row["ext"],
        size_bytes=int(row["size_bytes"]),
        n_pages=row["n_pages"],
        n_chunks=row["n_chunks"],
        status=row["status"],
        error=row["error"],
        parser=row.get("parser"),
        parser_note=row.get("parser_note"),
        uploaded_at=row["uploaded_at"],
    )


def list_all() -> list[DocumentOut]:
    return [to_out(row) for row in db.list_documents()]


async def create(files: list[UploadFile]) -> list[DocumentOut]:
    created: list[DocumentOut] = []
    for file in files:
        payload = await file.read()
        try:
            meta = upload.validate_upload(file.filename or "", payload)
        except ValueError as exc:
            raise ApiError("invalid_upload", str(exc)) from exc
        path = upload.save_upload(meta, payload)
        pages = upload.page_count(path, meta["ext"])
        backend = (
            config.choose_backend(meta["ext"], pages)
            if meta["ext"] not in (".md", ".txt")
            else "local"
        )
        row, is_new = db.create_document(
            filename=meta["filename"],
            sha256=meta["sha256"],
            ext=meta["ext"],
            size_bytes=meta["size_bytes"],
            parser=backend,
            status="uploaded",
            n_pages=pages or None,
        )
        if is_new:
            upload.submit(row["id"])
        created.append(to_out(db.get_document(row["id"]) or row))
    return created


def markdown(doc_id: str) -> MarkdownOut:
    row = db.get_document(doc_id)
    if row is None:
        raise ApiError("not_found", "Document not found.", 404)
    text = read_markdown(doc_id)
    if text is None:
        raise ApiError(
            "markdown_unavailable", "Markdown chưa sẵn sàng cho tài liệu này.", 409
        )
    body, clipped = truncate(text)
    return MarkdownOut(
        text=body,
        truncated=clipped,
        parser=row.get("parser"),
        parser_note=row.get("parser_note"),
    )


def markdown_download(doc_id: str) -> tuple[object, str]:
    row = db.get_document(doc_id)
    if row is None:
        raise ApiError("not_found", "Document not found.", 404)
    try:
        path = markdown_path(doc_id)
    except ValueError as exc:
        raise ApiError("not_found", "Document not found.", 404) from exc
    if not path.is_file():
        raise ApiError(
            "markdown_unavailable", "Markdown chưa sẵn sàng cho tài liệu này.", 409
        )
    return path, download_name(row["filename"])


def reparse(doc_id: str, backend: str, store) -> DocumentOut:
    row = db.get_document(doc_id)
    if row is None:
        raise ApiError("not_found", "Document not found.", 404)
    if backend == "llamaparse" and not config.LLAMA_CLOUD_API_KEY:
        raise ApiError(
            "llama_key_missing",
            "LLAMA_CLOUD_API_KEY is missing; choose MarkItDown instead.",
            400,
        )
    upload.reingest(doc_id, store, backend)
    return to_out(db.get_document(doc_id) or row)


def remove(doc_id: str, store) -> int:
    return upload.delete_document(doc_id, store)


def retry(doc_id: str) -> None:
    upload.retry(doc_id)
