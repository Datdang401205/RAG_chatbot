import hashlib
import io
import logging
import math
import re
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from src import config, db
from src.cache import cache_resource
from src.ingest import PARSE_EXTS, ingest_document
from src.parser import has_cache

logger = logging.getLogger("rag.upload")

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_CONFIRMED: set[str] = set()
_CONFIRM_LOCK = threading.Lock()


def validate_upload(
    name: str, payload: bytes, allowed: set[str] | None = None, max_mb: int | None = None
) -> dict:
    raw = str(name)
    if not raw or raw in (".", "..") or "/" in raw or "\\" in raw or ".." in raw:
        raise ValueError("Invalid filename")
    clean = _CONTROL.sub("", raw).strip()
    if not clean or clean != raw:
        raise ValueError("Invalid filename")
    ext = Path(clean).suffix.lower()
    allowed = config.UPLOAD_EXTENSIONS if allowed is None else allowed
    if ext not in allowed:
        raise ValueError(f"Unsupported file type: {ext or 'none'}")
    content = bytes(payload)
    if not content:
        raise ValueError("Empty file")
    limit_mb = config.MAX_UPLOAD_MB if max_mb is None else max_mb
    if len(content) > limit_mb * 1024 * 1024:
        raise ValueError(f"File exceeds {limit_mb} MB")
    return {
        "filename": clean,
        "ext": ext,
        "size_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    }


def save_upload(meta: dict, payload: bytes) -> Path:
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = config.UPLOAD_DIR / f"{meta['sha256']}{meta['ext']}"
    if not path.exists():
        path.write_bytes(bytes(payload))
    return path


def page_count_bytes(payload: bytes, ext: str) -> int:
    if ext == ".pdf":
        from pypdf import PdfReader

        return len(PdfReader(io.BytesIO(payload)).pages)
    if ext in (".md", ".txt"):
        text = payload.decode("utf-8", errors="ignore")
        return max(1, math.ceil(len(text) / 3000))
    if not payload:
        return 0
    if ext not in (".pptx", ".xlsx", ".docx"):
        return 1
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        if ext == ".pptx":
            return sum(
                1
                for name in archive.namelist()
                if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)
            )
        if ext == ".xlsx":
            xml = archive.read("xl/workbook.xml").decode("utf-8", "ignore")
            return len(re.findall(r"<sheet\b", xml))
        if ext == ".docx":
            xml = archive.read("word/document.xml").decode("utf-8", "ignore")
            return xml.count('w:type="page"') + 1
    return 0


def page_count(path: Path, ext: str) -> int:
    if not path.is_file():
        return 0
    return page_count_bytes(path.read_bytes(), ext)


@cache_resource(show_spinner=False)
def get_executor() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=1, thread_name_prefix="rag-ingest")


def confirm_large(doc_id: str) -> None:
    with _CONFIRM_LOCK:
        _CONFIRMED.add(doc_id)


def _consume_confirmation(doc_id: str) -> bool:
    with _CONFIRM_LOCK:
        if doc_id in _CONFIRMED:
            _CONFIRMED.remove(doc_id)
            return True
        return False


def submit(doc_id: str):
    return get_executor().submit(_run, doc_id)


def _run(doc_id: str) -> dict:
    row = db.get_document(doc_id)
    if row is None or row["status"] == "deleted":
        return {}
    try:
        path = config.UPLOAD_DIR / f"{row['sha256']}{row['ext']}"
        pages = page_count(path, row["ext"])
        backend = (
            row["parser"]
            if row["parser"] in ("markitdown", "llamaparse")
            else config.choose_backend(row["ext"], pages)
        )
        cached = has_cache(path, backend) if backend in ("markitdown", "llamaparse") else False
        db.set_status(doc_id, "parsing", error=None, n_pages=pages or None, force=True)
        if (
            backend == "llamaparse"
            and not cached
            and pages > config.MAX_PARSE_PAGES
            and not _consume_confirmation(doc_id)
        ):
            raise RuntimeError(
                f"Document has {pages} pages; confirm parsing above "
                f"{config.MAX_PARSE_PAGES}"
            )
        result = ingest_document(
            doc_id,
            on_status=lambda _: db.set_status(doc_id, "embedding", force=True),
            backend=backend,
            pages=pages,
        )
        db.set_parser(doc_id, result["parser"], result.get("parser_note"))
        db.set_status(
            doc_id,
            "ready",
            n_pages=result["pages"] or pages or None,
            n_chunks=result["chunks"],
            force=True,
        )
        return result
    except Exception as exc:
        logger.exception("ingest failed for doc_id=%s", doc_id)
        db.set_status(doc_id, "failed", error=str(exc), force=True)
        return {"error": str(exc)}


def retry(doc_id: str):
    db.set_status(doc_id, "uploaded", error=None, force=True)
    return submit(doc_id)


def reingest(doc_id: str, store, backend: str | None = None):
    row = db.get_document(doc_id)
    if row is None:
        raise KeyError(doc_id)
    if backend is not None and backend not in ("markitdown", "llamaparse"):
        raise ValueError(f"Unknown backend: {backend}")
    ids = store.get(where={"doc_id": doc_id}, include=[]).get("ids") or []
    if ids:
        store.delete(ids=ids)
    db.set_parser(doc_id, backend or row["parser"], None)
    db.set_status(doc_id, "uploaded", error=None, n_chunks=0, force=True)
    return submit(doc_id)


def delete_document(doc_id: str, store) -> int:
    row = db.get_document(doc_id)
    if row is None:
        raise KeyError(doc_id)
    ids = store.get(where={"doc_id": doc_id}, include=[]).get("ids") or []
    if ids:
        store.delete(ids=ids)
    path = config.UPLOAD_DIR / f"{row['sha256']}{row['ext']}"
    if path.is_file() and not db.other_active_with_sha(row["sha256"], doc_id):
        path.unlink()
    db.set_status(doc_id, "deleted", error=None, force=True)
    return len(ids)


def reconcile(store=None, stale_minutes: int | None = None) -> list[dict]:
    if store is None:
        from src.chain import get_vectorstore

        store = get_vectorstore()
    data = store.get(include=["metadatas"])
    present = {
        metadata.get("doc_id")
        for metadata in (data.get("metadatas") or [])
        if metadata and metadata.get("doc_id")
    }
    return db.reconcile(
        vector_ids=lambda row: [row["id"]] if row["id"] in present else [],
        file_exists=lambda row, path: path.is_file(),
        stale_minutes=stale_minutes,
    )


def register_ingested_files() -> dict:
    from src import migrate

    return migrate.run(backup=False)
