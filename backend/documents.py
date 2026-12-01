from fastapi import UploadFile
from src import config, db, upload
from src.markdown import download_name, markdown_path, read_markdown, truncate

from backend import limits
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
        sample=bool(row.get("is_seed") or row.get("owner_id") is None),
    )


def _require_readable(doc_id: str, owner_id: str | None = None) -> dict:
    row = db.get_document(doc_id)
    if row is None or row["status"] == "deleted":
        raise ApiError("not_found", "Document not found.", 404)
    if (
        owner_id is not None
        and row.get("owner_id") is not None
        and row["owner_id"] != owner_id
    ):
        raise ApiError("not_found", "Document not found.", 404)
    return row


def _require_mutable(doc_id: str, owner_id: str | None = None) -> dict:
    row = _require_readable(doc_id, owner_id)
    if row.get("is_seed") or row.get("owner_id") is None:
        raise ApiError(
            "sample_locked",
            "Tài liệu mẫu không thể thay đổi / Sample documents cannot be modified.",
            403,
        )
    return row


def list_all(owner_id: str | None = None) -> list[DocumentOut]:
    return [to_out(row) for row in db.list_documents(owner_id=owner_id)]


async def create(
    files: list[UploadFile], owner_id: str | None = None
) -> list[DocumentOut]:
    created: list[DocumentOut] = []
    slots = config.MAX_UPLOADED_DOCS
    if config.FREE_PROFILE:
        limits.ensure_capacity()
        if files:
            limits.ensure_upload_slot(owner_id=owner_id)
        slots = max(
            0, config.MAX_UPLOADED_DOCS - db.count_uploads(owner_id=owner_id)
        )
    new_count = 0
    for file in files:
        if config.FREE_PROFILE and new_count >= slots:
            raise ApiError(
                "upload_limit",
                "Demo chỉ nhận tối đa "
                f"{config.MAX_UPLOADED_DOCS} tài liệu tải lên / Demo allows at most {config.MAX_UPLOADED_DOCS} uploaded documents.",
                413,
            )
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
            owner_id=owner_id,
        )
        if is_new:
            new_count += 1
            upload.submit(row["id"])
        created.append(to_out(db.get_document(row["id"]) or row))
    return created


def markdown(doc_id: str, owner_id: str | None = None) -> MarkdownOut:
    row = _require_readable(doc_id, owner_id)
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


def markdown_download(
    doc_id: str, owner_id: str | None = None
) -> tuple[object, str]:
    row = _require_readable(doc_id, owner_id)
    try:
        path = markdown_path(doc_id)
    except ValueError as exc:
        raise ApiError("not_found", "Document not found.", 404) from exc
    if not path.is_file():
        raise ApiError(
            "markdown_unavailable", "Markdown chưa sẵn sàng cho tài liệu này.", 409
        )
    return path, download_name(row["filename"])


def reparse(
    doc_id: str, backend: str, store, owner_id: str | None = None
) -> DocumentOut:
    row = _require_mutable(doc_id, owner_id)
    if config.FREE_PROFILE and backend == "llamaparse":
        raise ApiError(
            "parser_disabled",
            "LlamaParse is disabled in the free profile; choose MarkItDown instead.",
            400,
        )
    if backend == "llamaparse" and not config.LLAMA_CLOUD_API_KEY:
        raise ApiError(
            "llama_key_missing",
            "LLAMA_CLOUD_API_KEY is missing; choose MarkItDown instead.",
            400,
        )
    upload.reingest(doc_id, store, backend)
    return to_out(db.get_document(doc_id) or row)


def remove(doc_id: str, store, owner_id: str | None = None) -> int:
    _require_mutable(doc_id, owner_id)
    return upload.delete_document(doc_id, store)


def retry(doc_id: str, owner_id: str | None = None) -> None:
    _require_mutable(doc_id, owner_id)
    upload.retry(doc_id)
