"""Local MarkItDown and LlamaParse conversion with a shared local cache."""

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from functools import lru_cache
from pathlib import Path

from langchain_core.documents import Document

from src import config
from src.config import BASE_DIR, LLAMA_CLOUD_API_KEY, PARSE_CACHE_DIR, PARSE_TIER
from src.markdown import join_pages, markdown_path


def _cache_dir() -> Path:
    path = Path(PARSE_CACHE_DIR)
    return path if path.is_absolute() else BASE_DIR / path


CACHE_DIR = _cache_dir()
BACKENDS = ("markitdown", "llamaparse")
_SLIDE = re.compile(r"<!--\s*Slide number:\s*(\d+)\s*-->")
_SHEET = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
_HASH_NAME = re.compile(r"^[0-9a-f]{64}\.[a-z0-9]+$")


class ConversionError(RuntimeError):
    """A friendly, user-visible conversion failure."""


class ConvertedDocuments(list):
    """Documents plus the optional reason a backend was changed."""

    def __init__(self, docs=(), fallback_reason: str | None = None):
        super().__init__(docs)
        self.fallback_reason = fallback_reason


def _document(source: str, page: object | None, parser: str, text: str) -> Document:
    return Document(
        page_content=text,
        metadata={"source": source, "page": page, "parser": parser},
    )


def cache_path(path: Path, backend: str = "llamaparse") -> Path:
    """Return the cache file for a document's bytes and backend."""
    if backend not in BACKENDS:
        raise ValueError(f"Unknown backend: {backend}")
    digest = hashlib.sha1(path.read_bytes()).hexdigest()
    return CACHE_DIR / f"{digest}.{backend}.json"


def _legacy_cache_path(path: Path) -> Path:
    digest = hashlib.sha1(path.read_bytes()).hexdigest()
    return CACHE_DIR / f"{digest}.json"


def _find_cache(path: Path, backend: str) -> Path | None:
    current = cache_path(path, backend)
    if current.is_file():
        return current
    if backend == "llamaparse":
        legacy = _legacy_cache_path(path)
        if legacy.is_file():
            try:
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                legacy.rename(current)
                return current
            except OSError:
                return legacy
    return None


def has_cache(path: Path, backend: str) -> bool:
    """Check both current and legacy cache names without converting."""
    return _find_cache(path, backend) is not None


def _from_cache(path: Path, cache: Path, backend: str) -> ConvertedDocuments:
    data = json.loads(cache.read_text(encoding="utf-8"))
    parser = data.get("backend") or backend
    source = data.get("source") or path.name
    docs = []
    for page in data.get("pages", []):
        text = page.get("markdown")
        if not text:
            continue
        docs.append(
            _document(
                source,
                page.get("page"),
                page.get("parser") or parser,
                text,
            )
        )
    return ConvertedDocuments(docs, data.get("parser_note"))


def _write_cache(
    path: Path,
    backend: str,
    pages: list[dict],
    source: str,
    fallback_reason: str | None,
) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path(path, backend).write_text(
        json.dumps(
            {
                "source": source,
                "backend": backend,
                "parser_note": fallback_reason,
                "pages": pages,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def _check_local(
    path: Path, allow_data_dir: bool = False, require_root: bool = True
) -> Path:
    if not isinstance(path, Path) or isinstance(path, str):
        raise ConversionError("Only local file paths are accepted")
    raw = str(path).lower()
    if "://" in raw or raw.startswith("file:") or "\x00" in raw:
        raise ConversionError("URLs and user-supplied strings are not accepted")
    if not path.is_file():
        raise ConversionError(f"File not found: {path.name}")
    if path.suffix.lower() not in config.MARKITDOWN_EXTS:
        raise ConversionError(f"Unsupported file type: {path.suffix.lower() or 'none'}")
    if path.stat().st_size > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise ConversionError(f"File exceeds {config.MAX_UPLOAD_MB} MB")
    resolved = path.resolve()
    if require_root:
        roots = [Path(config.UPLOAD_DIR).resolve()]
        if allow_data_dir:
            roots.append(Path(config.DATA_DIR).resolve())
        if not any(resolved.is_relative_to(root) for root in roots):
            raise ConversionError("File is outside the trusted local storage")
        if resolved.parent == Path(config.UPLOAD_DIR).resolve() and not _HASH_NAME.fullmatch(
            resolved.name.lower()
        ):
            raise ConversionError("Uploaded file must use its hash-named storage path")
    return resolved


@lru_cache(maxsize=1)
def _converter():
    from markitdown import MarkItDown

    return MarkItDown(enable_plugins=False)


def _convert_with_timeout(path: Path) -> str:
    def run() -> str:
        result = _converter().convert_local(path)
        text = getattr(result, "markdown", None)
        if text is None:
            text = getattr(result, "text_content", "")
        return text or ""

    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rag-markitdown")
    try:
        future = pool.submit(run)
        try:
            return future.result(timeout=config.CONVERT_TIMEOUT_S)
        except FutureTimeout as exc:
            future.cancel()
            raise ConversionError(
                f"Conversion timed out after {config.CONVERT_TIMEOUT_S}s"
            ) from exc
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _split_markdown(text: str, ext: str) -> list[tuple[object | None, str]]:
    if ext == ".pptx":
        markers = list(_SLIDE.finditer(text))
        if markers:
            chunks = []
            if markers[0].start():
                chunks.append((None, text[: markers[0].start()].strip()))
            for index, marker in enumerate(markers):
                end = markers[index + 1].start() if index + 1 < len(markers) else len(text)
                chunks.append((int(marker.group(1)), text[marker.start() : end].strip()))
            return [(page, body) for page, body in chunks if body]
    if ext == ".xlsx":
        headings = list(_SHEET.finditer(text))
        if headings:
            chunks = []
            if headings[0].start():
                chunks.append((None, text[: headings[0].start()].strip()))
            for index, heading in enumerate(headings):
                end = (
                    headings[index + 1].start()
                    if index + 1 < len(headings)
                    else len(text)
                )
                chunks.append((heading.group(1).strip(), text[heading.start() : end].strip()))
            return [(page, body) for page, body in chunks if body]
    return [(None, text)]


def _short_reason(exc: Exception) -> str:
    message = " ".join(str(exc).split())
    return f"LlamaParse failed: {message[:180]}"


def _markitdown(
    path: Path,
    source: str | None,
    fallback_reason: str | None,
    allow_data_dir: bool,
) -> ConvertedDocuments:
    local = _check_local(path, allow_data_dir)
    text = _convert_with_timeout(local)
    if len(text) > config.CONVERT_MAX_CHARS:
        raise ConversionError(
            "Converted Markdown is too large "
            f"(over {config.CONVERT_MAX_CHARS:,} characters)"
        )
    pages = _split_markdown(text, local.suffix.lower())
    name = source or path.name
    docs = [_document(name, page, "markitdown", body) for page, body in pages]
    _write_cache(
        path,
        "markitdown",
        [{"page": page, "markdown": body} for page, body in pages],
        name,
        fallback_reason,
    )
    return ConvertedDocuments(docs, fallback_reason)


def _llama_pages(path: Path) -> list[dict]:
    from llama_cloud import LlamaCloud

    client = LlamaCloud()
    file = client.files.create(file=str(path), purpose="parse")
    result = client.parsing.parse(
        file_id=file.id,
        tier=PARSE_TIER,
        version="latest",
        expand=["markdown"],
    )
    markdown = getattr(result, "markdown", None)
    return [
        {"page": page.page_number, "markdown": page.markdown}
        for page in getattr(markdown, "pages", [])
        if page.success and page.markdown
    ]


def convert(
    path: Path,
    backend: str,
    *,
    pages: int | None = None,
    source: str | None = None,
    fallback_reason: str | None = None,
    allow_data_dir: bool = False,
) -> ConvertedDocuments:
    """Convert a validated local file with MarkItDown or cached/Live LlamaParse."""
    if backend not in BACKENDS:
        raise ValueError(f"Unknown backend: {backend}")
    if config.FREE_PROFILE and backend == "llamaparse":
        raise ConversionError("LlamaParse is disabled in the free profile")
    _check_local(path, allow_data_dir, require_root=backend == "markitdown")
    cache = _find_cache(path, backend)
    if cache is not None:
        return _from_cache(path, cache, backend)

    if backend == "markitdown":
        return _markitdown(path, source, fallback_reason, allow_data_dir)

    reason = fallback_reason
    if not LLAMA_CLOUD_API_KEY:
        reason = reason or "LLAMA_CLOUD_API_KEY missing"
    elif pages is not None and pages > config.MAX_PARSE_PAGES:
        reason = reason or f"page limit ({pages} > {config.MAX_PARSE_PAGES})"
    if reason:
        return _markitdown(path, source, reason, allow_data_dir)

    try:
        page_data = _llama_pages(path)
    except Exception as exc:
        return _markitdown(path, source, _short_reason(exc), allow_data_dir)
    if not page_data:
        return _markitdown(path, source, "LlamaParse returned no pages", allow_data_dir)

    name = source or path.name
    _write_cache(path, "llamaparse", page_data, name, None)
    return ConvertedDocuments(
        [_document(name, page["page"], "llamaparse", page["markdown"]) for page in page_data]
    )


def parse_to_documents(path: Path) -> list[Document]:
    """Backward-compatible LlamaParse entry point."""
    return convert(path, "llamaparse")


def save_markdown(doc_id: str, docs: list[Document]) -> Path:
    """Store one full Markdown file per document."""
    target = markdown_path(doc_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        join_pages([(doc.metadata.get("page"), doc.page_content) for doc in docs]),
        encoding="utf-8",
    )
    return target
