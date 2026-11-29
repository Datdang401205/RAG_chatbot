import hashlib
import shutil
from datetime import datetime
from pathlib import Path

from src import config, db, parser
from src.ingest import _list_files


def ensure_backup() -> Path | None:
    persist = Path(config.PERSIST_DIR)
    if not persist.exists():
        return None
    backups = sorted(
        config.BACKUP_DIR.glob("chroma_db_pre_migration_*"),
        key=lambda path: path.stat().st_mtime,
    )
    newest_source = max((path.stat().st_mtime for path in persist.rglob("*")), default=0)
    if backups and backups[-1].stat().st_mtime >= newest_source:
        return backups[-1]
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    target = config.BACKUP_DIR / (
        "chroma_db_pre_migration_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    )
    shutil.copytree(persist, target, dirs_exist_ok=True)
    return target


def _chunks(store, source: str, doc_id: str | None) -> int:
    data = store.get(where={"source": source}, include=["metadatas"])
    ids = data.get("ids") or []
    if doc_id and ids:
        metadatas = [dict(item or {}) for item in (data.get("metadatas") or [])]
        for metadata in metadatas:
            metadata["doc_id"] = doc_id
        store._collection.update(ids=ids, metadatas=metadatas)
    return len(ids)


def run(store=None, paths: list[Path] | None = None, backup: bool = True) -> dict:
    db.init()
    backup_path = ensure_backup() if backup else None
    if store is None:
        from src import chain

        store = chain.get_vectorstore()
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    files = paths if paths is not None else _list_files()
    created = duplicates = chunks = 0
    for path in files:
        path = Path(path)
        payload = path.read_bytes()
        if not payload:
            continue
        sha256 = hashlib.sha256(payload).hexdigest()
        ext = path.suffix.lower()
        destination = config.UPLOAD_DIR / f"{sha256}{ext}"
        if not destination.exists():
            destination.write_bytes(payload)
        count = _chunks(store, path.name, None)
        if count == 0 and paths is None:
            continue
        parser_name = (
            "llamaparse"
            if ext in config.PARSE_EXTS and parser.cache_path(path).exists()
            else "local"
        )
        row, is_new = db.create_document(
            filename=path.name,
            sha256=sha256,
            ext=ext,
            size_bytes=len(payload),
            parser=parser_name,
            status="ready",
        )
        _chunks(store, path.name, row["id"])
        chunks += count
        if is_new:
            created += 1
            db.set_status(row["id"], "ready", n_pages=None, n_chunks=count, force=True)
        else:
            duplicates += 1
    summary = {
        "files": len(files),
        "created": created,
        "duplicates": duplicates,
        "chunks": chunks,
        "backup": str(backup_path) if backup_path else "",
    }
    print(
        f"Migrate: {created} registered, {duplicates} duplicates, {chunks} chunks; "
        f"backup={summary['backup'] or 'none'}"
    )
    return summary
