import hashlib
import os
import shutil
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BUILD_DIR = Path(os.getenv("SEED_BUILD_DIR", "/tmp/rag-free-build"))
SEED_OUT = Path(os.getenv("SEED_OUT_DIR", "/opt/rag-free/seed"))
MODEL_OUT = Path(os.getenv("MODEL_OUT_DIR", "/opt/rag-free/model-cache"))

os.environ["DEPLOY_PROFILE"] = "free"
os.environ["TEMP_DIR"] = str(BUILD_DIR)
os.environ["FREE_SEED_DIR"] = str(SEED_OUT)
os.environ["FREE_MODEL_SOURCE_DIR"] = str(MODEL_OUT)
os.environ["PARSER_MODE"] = "markitdown"
os.environ["LLAMA_CLOUD_API_KEY"] = ""

for path in (BUILD_DIR, SEED_OUT, MODEL_OUT):
    path.mkdir(parents=True, exist_ok=True)

from src import chain, config, db, ingest, upload


def copy_tree(source: Path, destination: Path) -> None:
    if source.is_dir():
        shutil.copytree(source, destination, dirs_exist_ok=True)
    elif source.is_file():
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)


def main() -> int:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.get_embeddings()
    files = sorted(
        path
        for path in config.SEED_DOCS_DIR.iterdir()
        if path.is_file() and path.suffix.lower() in {".md", ".txt"}
    )
    if not files:
        raise SystemExit("No synthetic demo documents found")

    ingest.ingest(paths=files, reset=True)
    store = chain.get_vectorstore(check_embedding=False)
    data = store.get(include=["metadatas"])
    counts = Counter(
        str(metadata.get("source", ""))
        for metadata in (data.get("metadatas") or [])
        if metadata
    )

    for path in files:
        payload = path.read_bytes()
        meta = upload.validate_upload(path.name, payload)
        saved = upload.save_upload(meta, payload)
        pages = upload.page_count(saved, meta["ext"]) or 1
        doc_id = "seed-" + hashlib.sha1(path.name.encode("utf-8")).hexdigest()[:12]
        parser = "local" if meta["ext"] in {".md", ".txt"} else "markitdown"
        row, _ = db.create_document(
            filename=meta["filename"],
            sha256=meta["sha256"],
            ext=meta["ext"],
            size_bytes=meta["size_bytes"],
            parser=parser,
            status="ready",
            n_pages=pages,
            n_chunks=int(counts.get(path.name, 0)),
            doc_id=doc_id,
            is_seed=True,
        )
        db.mark_seed(row["id"])
        markdown = config.MARKDOWN_DIR / f"{doc_id}.md"
        markdown.parent.mkdir(parents=True, exist_ok=True)
        markdown.write_text(payload.decode("utf-8", errors="ignore"), encoding="utf-8")

    for name in ("storage", "chroma", "uploads", "markdown", "parse-cache"):
        copy_tree(config.TEMP_DIR / name, SEED_OUT / name)
    copy_tree(config.MODEL_CACHE_DIR, MODEL_OUT)

    print(f"seed_docs={len(files)} chunks={sum(counts.values())}")
    print(f"seed_dir={SEED_OUT}")
    print(f"model_dir={MODEL_OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
