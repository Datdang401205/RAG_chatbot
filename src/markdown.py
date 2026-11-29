"""Shared helpers for storing and serving converted Markdown."""

import re
from collections.abc import Sequence
from pathlib import Path

from src import config

MARKDOWN_LIMIT = 200_000
_DOC_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def markdown_path(doc_id: str) -> Path:
    if not _DOC_ID.fullmatch(str(doc_id)):
        raise ValueError("Invalid document id")
    return config.MARKDOWN_DIR / f"{doc_id}.md"


def read_markdown(doc_id: str) -> str | None:
    path = markdown_path(doc_id)
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8", errors="ignore")


def truncate(text: str, limit: int = MARKDOWN_LIMIT) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def join_pages(pages: Sequence[tuple[object | None, str]]) -> str:
    parts: list[str] = []
    previous = object()
    for page, text in pages:
        if page is not None and page != previous:
            parts.append(f"<!-- page {page} -->")
        parts.append(text.strip("\n"))
        previous = page
    return "\n\n".join(part for part in parts if part)


def download_name(filename: str) -> str:
    stem = Path(str(filename)).name
    stem = Path(stem).stem
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._")
    return f"{clean[:80] or 'document'}.md"
