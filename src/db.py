import argparse
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src import config

_LOCK = threading.RLock()
_CONNECTIONS: dict[str, sqlite3.Connection] = {}
STATUSES = ("uploaded", "parsing", "embedding", "ready", "failed", "deleted")
ALLOWED = {
    "uploaded": {"parsing", "failed", "deleted"},
    "parsing": {"embedding", "failed", "deleted"},
    "embedding": {"ready", "failed", "deleted"},
    "ready": {"embedding", "failed", "deleted"},
    "failed": {"uploaded", "deleted"},
    "deleted": {"uploaded"},
}
MIGRATIONS = (
    "CREATE TABLE IF NOT EXISTS schema_version "
    "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE documents ("
    "id TEXT PRIMARY KEY, filename TEXT NOT NULL, sha256 TEXT NOT NULL, "
    "ext TEXT NOT NULL, size_bytes INTEGER NOT NULL, status TEXT NOT NULL "
    "CHECK (status IN ('uploaded','parsing','embedding','ready','failed','deleted')), "
    "error TEXT, n_pages INTEGER, n_chunks INTEGER, parser TEXT NOT NULL "
    "CHECK (parser IN ('llamaparse','local')), "
    "uploaded_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
    "CREATE UNIQUE INDEX documents_sha256_active ON documents(sha256) "
    "WHERE status != 'deleted'",
    "CREATE INDEX documents_status_updated ON documents(status, updated_at)",
    "ALTER TABLE documents ADD COLUMN parser_note TEXT",
    "CREATE TABLE documents_v5 ("
    "id TEXT PRIMARY KEY, filename TEXT NOT NULL, sha256 TEXT NOT NULL, "
    "ext TEXT NOT NULL, size_bytes INTEGER NOT NULL, status TEXT NOT NULL "
    "CHECK (status IN ('uploaded','parsing','embedding','ready','failed','deleted')), "
    "error TEXT, n_pages INTEGER, n_chunks INTEGER, parser TEXT NOT NULL "
    "CHECK (parser IN ('llamaparse','markitdown','local')), parser_note TEXT, "
    "uploaded_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
    "INSERT INTO documents_v5 (id, filename, sha256, ext, size_bytes, status, "
    "error, n_pages, n_chunks, parser, parser_note, uploaded_at, updated_at) "
    "SELECT id, filename, sha256, ext, size_bytes, status, error, n_pages, "
    "n_chunks, parser, parser_note, uploaded_at, updated_at FROM documents",
    "DROP TABLE documents",
    "ALTER TABLE documents_v5 RENAME TO documents",
    "CREATE UNIQUE INDEX documents_sha256_active ON documents(sha256) "
    "WHERE status != 'deleted'",
    "CREATE INDEX documents_status_updated ON documents(status, updated_at)",
    "ALTER TABLE documents ADD COLUMN is_seed INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE documents ADD COLUMN owner_id TEXT",
    "DROP INDEX IF EXISTS documents_sha256_active",
    "CREATE UNIQUE INDEX IF NOT EXISTS documents_owner_sha256_active "
    "ON documents(COALESCE(owner_id, ''), sha256) WHERE status != 'deleted'",
    "CREATE INDEX IF NOT EXISTS documents_owner_id ON documents(owner_id)",
)
_PARSERS = ("llamaparse", "markitdown", "local")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connection(path: Path | str | None = None) -> sqlite3.Connection:
    key = str(Path(path or config.DB_PATH))
    with _LOCK:
        conn = _CONNECTIONS.get(key)
        if conn is None:
            Path(key).parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                key, timeout=30, isolation_level=None, check_same_thread=False
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=30000")
            _CONNECTIONS[key] = conn
        return conn


def reset_connections() -> None:
    with _LOCK:
        for conn in _CONNECTIONS.values():
            conn.close()
        _CONNECTIONS.clear()


def _rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    with _LOCK:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


def _row(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> dict | None:
    rows = _rows(conn, sql, params)
    return rows[0] if rows else None


@contextmanager
def transaction(conn: sqlite3.Connection | None = None):
    conn = conn or connection()
    with _LOCK:
        if conn.in_transaction:
            yield conn
            return
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def version(conn: sqlite3.Connection | None = None) -> int:
    conn = conn or connection()
    init(conn)
    row = _row(conn, "SELECT MAX(version) AS v FROM schema_version")
    return int(row["v"] or 0) if row else 0


def init(conn: sqlite3.Connection | None = None) -> None:
    conn = conn or connection()
    with _LOCK:
        exists = _row(
            conn,
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name = 'schema_version'",
        )
        current = 0
        if exists:
            current = int(
                (_row(conn, "SELECT MAX(version) AS v FROM schema_version") or {"v": 0})["v"]
                or 0
            )
        for number, sql in enumerate(MIGRATIONS, 1):
            if number <= current:
                continue
            with transaction(conn):
                conn.execute(sql)
                conn.execute(
                    "INSERT INTO schema_version(version) VALUES (?)", (number,)
                )


def create_document(
    filename: str,
    sha256: str,
    ext: str,
    size_bytes: int,
    parser: str,
    status: str = "uploaded",
    n_pages: int | None = None,
    n_chunks: int | None = None,
    parser_note: str | None = None,
    doc_id: str | None = None,
    is_seed: bool = False,
    owner_id: str | None = None,
) -> tuple[dict, bool]:
    if status not in STATUSES or parser not in _PARSERS:
        raise ValueError("invalid status or parser")
    conn = connection()
    init(conn)
    existing = _row(
        conn,
        "SELECT * FROM documents "
        "WHERE COALESCE(owner_id, '') = COALESCE(?, '') "
        "AND sha256 = ? AND status != 'deleted'",
        (owner_id, sha256),
    )
    if existing:
        return existing, False
    now = _now()
    record = (
        doc_id or str(uuid.uuid4()),
        filename,
        sha256,
        ext,
        size_bytes,
        status,
        None,
        n_pages,
        n_chunks,
        parser,
        parser_note,
        now,
        now,
        int(is_seed),
        owner_id,
    )
    try:
        with transaction(conn):
            conn.execute(
                "INSERT INTO documents (id, filename, sha256, ext, size_bytes, "
                "status, error, n_pages, n_chunks, parser, parser_note, "
                "uploaded_at, updated_at, is_seed, owner_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                record,
            )
    except sqlite3.IntegrityError:
        existing = _row(
            conn,
            "SELECT * FROM documents "
            "WHERE COALESCE(owner_id, '') = COALESCE(?, '') "
            "AND sha256 = ? AND status != 'deleted'",
            (owner_id, sha256),
        )
        if existing:
            return existing, False
        raise
    return get_document(record[0], conn), True


def get_document(doc_id: str, conn: sqlite3.Connection | None = None) -> dict | None:
    conn = conn or connection()
    init(conn)
    return _row(conn, "SELECT * FROM documents WHERE id = ?", (doc_id,))


def list_documents(
    statuses: tuple[str, ...] | None = None,
    conn: sqlite3.Connection | None = None,
    owner_id: str | None = None,
) -> list[dict]:
    conn = conn or connection()
    init(conn)
    where: list[str] = []
    params: list = []
    if statuses:
        marks = ",".join("?" for _ in statuses)
        where.append(f"status IN ({marks})")
        params.extend(statuses)
    else:
        where.append("status != 'deleted'")
    if owner_id is not None:
        where.append("(owner_id = ? OR owner_id IS NULL)")
        params.append(owner_id)
    return _rows(
        conn,
        f"SELECT * FROM documents WHERE {' AND '.join(where)} ORDER BY uploaded_at DESC",
        tuple(params),
    )


def stats(owner_id: str | None = None) -> dict:
    rows = list_documents(owner_id=owner_id)
    return {
        "documents": len(rows),
        "ready": sum(row["status"] == "ready" for row in rows),
        "chunks": sum(row["n_chunks"] or 0 for row in rows),
        "active": sum(row["status"] in ("uploaded", "parsing", "embedding") for row in rows),
    }


def set_status(
    doc_id: str,
    status: str,
    error: str | None = None,
    n_pages: int | None = None,
    n_chunks: int | None = None,
    force: bool = False,
) -> dict:
    if status not in STATUSES:
        raise ValueError(f"invalid status: {status}")
    conn = connection()
    row = get_document(doc_id, conn)
    if row is None:
        raise KeyError(doc_id)
    if not force and status not in ALLOWED.get(row["status"], set()):
        raise ValueError(f"invalid transition {row['status']} -> {status}")
    fields = ["status = ?", "updated_at = ?"]
    values: list = [status, _now()]
    for column, value in (("error", error), ("n_pages", n_pages), ("n_chunks", n_chunks)):
        if value is not None or column == "error":
            fields.append(f"{column} = ?")
            values.append(value)
    values.append(doc_id)
    with transaction(conn):
        conn.execute(f"UPDATE documents SET {', '.join(fields)} WHERE id = ?", tuple(values))
    return get_document(doc_id, conn)


def set_parser(doc_id: str, parser: str, note: str | None = None) -> dict:
    """Record the backend actually used and a short fallback reason."""
    if parser not in _PARSERS:
        raise ValueError(f"invalid parser: {parser}")
    conn = connection()
    init(conn)
    with transaction(conn):
        conn.execute(
            "UPDATE documents SET parser = ?, parser_note = ?, updated_at = ? "
            "WHERE id = ?",
            (parser, note, _now(), doc_id),
        )
    return get_document(doc_id, conn)


def mark_seed(doc_id: str) -> dict:
    conn = connection()
    init(conn)
    with transaction(conn):
        conn.execute(
            "UPDATE documents SET is_seed = 1, updated_at = ? WHERE id = ?",
            (_now(), doc_id),
        )
    return get_document(doc_id, conn)


def count_uploads(owner_id: str | None = None) -> int:
    conn = connection()
    init(conn)
    if owner_id is not None:
        rows = _rows(
            conn,
            "SELECT id FROM documents WHERE status != 'deleted' "
            "AND COALESCE(is_seed, 0) = 0 AND owner_id = ?",
            (owner_id,),
        )
    else:
        rows = _rows(
            conn,
            "SELECT id FROM documents WHERE status != 'deleted' "
            "AND COALESCE(is_seed, 0) = 0",
        )
    return len(rows)


def seed_count() -> int:
    rows = _rows(
        connection(),
        "SELECT id FROM documents WHERE status != 'deleted' AND is_seed = 1",
    )
    return len(rows)


def other_active_with_sha(sha256: str, exclude_id: str) -> bool:
    rows = _rows(
        connection(),
        "SELECT id FROM documents WHERE sha256 = ? AND status != 'deleted' AND id != ?",
        (sha256, exclude_id),
    )
    return bool(rows)


def reconcile(
    vector_ids=None,
    file_exists=None,
    stale_minutes: int | None = None,
) -> list[dict]:
    vector_ids = vector_ids or (lambda row: [])
    file_exists = file_exists or (lambda row, path: True)
    minutes = config.RECONCILE_STALE_MINUTES if stale_minutes is None else stale_minutes
    idle_after = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    changed = []
    for row in list_documents():
        status = row["status"]
        error = None
        if status in ("uploaded", "parsing", "embedding"):
            if minutes <= 0:
                stale = True
            elif status == "uploaded":
                stale = False
            else:
                try:
                    stamp = datetime.fromisoformat(row["updated_at"])
                    stale = stamp.astimezone(timezone.utc) < idle_after
                except (TypeError, ValueError):
                    stale = True
            if stale:
                error = "interrupted"
        elif status == "ready":
            path = config.UPLOAD_DIR / f"{row['sha256']}{row['ext']}"
            if not vector_ids(row):
                error = "missing vectors, re-ingest"
            elif not file_exists(row, path):
                error = "missing file, re-upload"
        if error:
            changed.append(set_status(row["id"], "failed", error, force=True))
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m src.db")
    parser.add_argument("command", choices=["migrate"])
    args = parser.parse_args()
    if args.command == "migrate":
        from src.migrate import run

        run()


if __name__ == "__main__":
    main()
