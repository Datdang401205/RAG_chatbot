"""Load documents, split, embed, and persist to Chroma."""

import argparse
import hashlib
import sys
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from langchain_core.documents import Document
from langchain_text_splitters import (
    MarkdownHeaderTextSplitter,
    RecursiveCharacterTextSplitter,
)

from src.chain import ensure_embed_model
from src.config import (
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    COLLECTION_NAME,
    DATA_DIR,
    EMBED_MODEL,
    MARKDOWN_EXTS,
    PARSE_EXTS,
    PERSIST_DIR,
    SUPPORTED_EXTENSIONS,
    choose_backend,
    get_embeddings,
)
from src.parser import cache_path, convert, save_markdown

if TYPE_CHECKING:
    from langchain_chroma import Chroma


def _list_files() -> list[Path]:
    extensions = SUPPORTED_EXTENSIONS | MARKDOWN_EXTS
    return sorted(
        p
        for p in DATA_DIR.rglob("*")
        if p.is_file()
        and p.suffix.lower() in extensions
        and not p.name.startswith("TEST_")
    )


def _load(path: Path) -> list[Document]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    if not text.strip():
        return []
    return [Document(page_content=text, metadata={"source": path.name})]


def _chunk_id(chunk: Document, index: int) -> str:
    source = chunk.metadata.get("source", "unknown")
    page = chunk.metadata.get("page", 0)
    raw = f"{source}|{page}|{index}|{chunk.page_content}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _split(docs: list[Document], markdown: bool) -> list[Document]:
    if markdown:
        header_splitter = MarkdownHeaderTextSplitter(
            headers_to_split_on=[("#", "h1"), ("##", "h2"), ("###", "h3")]
        )
        header_docs = []
        for doc in docs:
            for chunk in header_splitter.split_text(doc.page_content):
                chunk.metadata.update(doc.metadata)
                header_docs.append(chunk)
        docs = header_docs
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP
    )
    return splitter.split_documents(docs)


def _add_chunks(
    store: "Chroma",
    docs: list[Document],
    source: str,
    markdown: bool,
    existing: set[str],
    doc_id: str | None = None,
) -> int:
    chunks = _split(docs, markdown)
    chunk_ids = [_chunk_id(chunk, index) for index, chunk in enumerate(chunks)]
    source_ids = set(
        store.get(where={"source": source}, include=[]).get("ids") or []
    )
    stale_ids = sorted(source_ids - set(chunk_ids))
    if stale_ids:
        store.delete(ids=stale_ids)
        existing.difference_update(stale_ids)
    run_ts = datetime.now().isoformat(timespec="seconds")
    new_chunks, new_ids = [], []
    for chunk, chunk_id in zip(chunks, chunk_ids):
        if chunk_id in existing:
            continue
        existing.add(chunk_id)
        chunk.metadata["source"] = source
        chunk.metadata["ingested_at"] = run_ts
        if doc_id:
            chunk.metadata["doc_id"] = doc_id
        new_chunks.append(chunk)
        new_ids.append(chunk_id)
    if new_chunks:
        store.add_documents(new_chunks, ids=new_ids)
    return len(new_chunks)


def ingest(
    reset: bool = False,
    paths: list[Path] | None = None,
    on_progress=None,
) -> dict:
    """Ingest new files from the data directory into ./chroma_db and return counts."""
    from langchain_chroma import Chroma

    if not DATA_DIR.exists():
        print(f"Data directory not found: {DATA_DIR}")
        return {"files": 0, "chunks": 0, "skipped": 0, "parsed": 0, "cached": 0}

    files = (
        _list_files()
        if paths is None
        else sorted({Path(p).resolve() for p in paths if Path(p).is_file()})
    )
    if not files:
        print(f"No supported documents found in {DATA_DIR}.")
        return {"files": 0, "chunks": 0, "skipped": 0, "parsed": 0, "cached": 0}

    store = Chroma(
        collection_name=COLLECTION_NAME,
        persist_directory=str(PERSIST_DIR),
        embedding_function=get_embeddings(),
        collection_metadata={"embed_model": EMBED_MODEL},
    )
    if reset:
        store.reset_collection()
    else:
        ensure_embed_model(store)
    existing = set(store.get().get("ids") or [])

    total = parsed = cached = skipped = failed = 0
    for done, path in enumerate(files, 1):
        try:
            ext = path.suffix.lower()
            is_parse = ext in MARKDOWN_EXTS
            if is_parse:
                from src import upload

                cached += bool(cache_path(path, "llamaparse").exists()) or bool(
                    cache_path(path, "markitdown").exists()
                )
                pages = upload.page_count_bytes(path.read_bytes(), ext) or None
                backend = choose_backend(ext, pages)
                docs = convert(path, backend, pages=pages, allow_data_dir=True)
                parsed += bool(docs)
            else:
                docs = _load(path)
            if not docs:
                print(f"Skipped (empty or unparsed): {path.name}")
                skipped += 1
                continue
            source = docs[0].metadata.get("source", path.name)
            added = _add_chunks(store, docs, source, is_parse, existing)
            if not added:
                skipped += 1
                continue
            total += added
            print(f"Ingested {path.name} ({added} chunks)")
        except Exception as exc:
            print(f"Failed {path.name}: {exc}")
            failed += 1
        finally:
            if on_progress:
                on_progress(done, len(files), path.name)

    if total == 0 and failed == 0:
        print("All documents already ingested.")
    print(
        f"Done. Added {total} chunks to {PERSIST_DIR} | "
        f"parsed: {parsed} files, cached: {cached}."
    )
    return {
        "files": len(files),
        "chunks": total,
        "skipped": skipped,
        "parsed": parsed,
        "cached": cached,
    }


def ingest_document(doc_id: str, on_status=None, backend=None, pages=None) -> dict:
    """Parse one uploaded document and reuse the existing split/dedup/ingest path."""
    from src import config, db
    from src.chain import get_vectorstore

    row = db.get_document(doc_id)
    if row is None:
        raise KeyError(doc_id)
    path = Path(config.UPLOAD_DIR) / f"{row['sha256']}{row['ext']}"
    if not path.is_file():
        raise FileNotFoundError(f"Uploaded file is missing for {row['filename']}")
    is_parse = row["ext"] in MARKDOWN_EXTS
    parser_used = "local"
    parser_note = None
    if is_parse:
        backend = (
            backend
            if backend in ("markitdown", "llamaparse")
            else choose_backend(row["ext"], pages)
        )
        docs = convert(path, backend, pages=pages, source=row["filename"])
        parser_used = docs[0].metadata.get("parser", backend) if docs else backend
        parser_note = getattr(docs, "fallback_reason", None)
    else:
        docs = _load(path)
    if not docs:
        raise RuntimeError("No text extracted from the document")
    for doc in docs:
        doc.metadata["source"] = row["filename"]
        doc.metadata.setdefault("page", 1)
        doc.metadata.setdefault("parser", parser_used)
    pages = len({doc.metadata.get("page", 1) for doc in docs})
    save_markdown(doc_id, docs)
    if on_status:
        on_status("embedding")
    store = get_vectorstore()
    existing = set(store.get(include=[]).get("ids") or [])
    added = _add_chunks(
        store, docs, row["filename"], is_parse, existing, doc_id=doc_id
    )
    return {
        "chunks": added,
        "pages": pages,
        "parser": parser_used,
        "parser_note": parser_note,
    }


def _store(store: "Chroma | None" = None) -> "Chroma":
    from langchain_chroma import Chroma

    if store is not None:
        return store
    return Chroma(
        collection_name=COLLECTION_NAME,
        persist_directory=str(PERSIST_DIR),
        embedding_function=get_embeddings(),
        collection_metadata={"embed_model": EMBED_MODEL},
    )


def list_documents(store: "Chroma | None" = None) -> list[dict]:
    store = _store(store)
    data = store.get(include=["metadatas"])
    grouped: dict[str, dict] = {}
    for metadata in data.get("metadatas") or []:
        if not metadata:
            continue
        source = metadata.get("source", "unknown")
        entry = grouped.setdefault(source, {"chunks": 0, "last": ""})
        entry["chunks"] += 1
        ts = metadata.get("ingested_at")
        if ts and ts > entry["last"]:
            entry["last"] = ts
    documents = []
    for source, entry in grouped.items():
        last = entry["last"]
        path = DATA_DIR / source
        if not last and path.exists():
            last = datetime.fromtimestamp(path.stat().st_mtime).isoformat(
                timespec="seconds"
            )
        documents.append(
            {
                "source": source,
                "name": Path(source).name,
                "type": Path(source).suffix.lower().lstrip(".").upper() or "?",
                "chunks": entry["chunks"],
                "last_ingested": last.replace("T", " ")[:16] if last else "—",
            }
        )
    return sorted(documents, key=lambda item: item["name"].lower())


def delete_document(
    source: str, delete_file: bool = False, store: "Chroma | None" = None
) -> int:
    store = _store(store)
    ids = store.get(where={"source": source}, include=[]).get("ids") or []
    if ids:
        store.delete(ids=ids)
    if delete_file:
        path = (DATA_DIR / source).resolve()
        try:
            path.relative_to(DATA_DIR.resolve())
        except ValueError:
            path = None
        if path and path.is_file():
            path.unlink()
    return len(ids)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    try:
        from src import db, upload

        ingest(reset=args.reset)
        upload.register_ingested_files()
        print(f"Registered documents: {db.stats()['documents']}")
    except Exception as exc:
        print(f"Error: {exc}")
        sys.exit(1)
