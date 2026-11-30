"""Environment and shared constants."""

import os
import tempfile
from pathlib import Path

from dotenv import load_dotenv

from src import perf
from src.cache import cache_resource

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"

DEPLOY_PROFILE = os.getenv("DEPLOY_PROFILE", "").strip().lower()
FREE_PROFILE = DEPLOY_PROFILE == "free"
load_dotenv(ENV_PATH, override=not FREE_PROFILE)

TEMP_DIR = Path(os.getenv("TEMP_DIR", Path(tempfile.gettempdir()) / "rag-free"))
FREE_SEED_DIR = Path(os.getenv("FREE_SEED_DIR", "/opt/rag-free/seed"))
FREE_MODEL_SOURCE_DIR = Path(os.getenv("FREE_MODEL_SOURCE_DIR", "/opt/rag-free/model-cache"))
FREE_EMBED_BACKEND = os.getenv("FREE_EMBED_BACKEND", "fastembed").strip().lower()
if FREE_EMBED_BACKEND not in {"fastembed", "cohere"}:
    FREE_EMBED_BACKEND = "fastembed"

if FREE_PROFILE:
    STORAGE_DIR = TEMP_DIR / "storage"
    DATA_DIR = TEMP_DIR / "uploads"
    PERSIST_DIR = TEMP_DIR / "chroma"
    DB_PATH = STORAGE_DIR / "app.db"
    UPLOAD_DIR = DATA_DIR
    BACKUP_DIR = TEMP_DIR / "backups"
    MARKDOWN_DIR = TEMP_DIR / "markdown"
    PARSE_CACHE_DIR = TEMP_DIR / "parse-cache"
    MODEL_CACHE_DIR = TEMP_DIR / "model-cache"
    MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "2"))
    MAX_PARSE_PAGES = int(os.getenv("MAX_PARSE_PAGES", "10"))
    MAX_UPLOADED_DOCS = int(os.getenv("MAX_UPLOADED_DOCS", "3"))
    MEMORY_LIMIT_MB = int(os.getenv("MEMORY_LIMIT_MB", "512"))
    CONCURRENT_CONVERSIONS = 1
    LLAMA_CLOUD_API_KEY = ""
    PARSER_MODE = "markitdown"
else:
    STORAGE_DIR = Path(os.getenv("STORAGE_DIR", BASE_DIR / "storage"))
    DATA_DIR = Path(os.getenv("DATA_DIR", STORAGE_DIR / "uploads"))
    PERSIST_DIR = Path(os.getenv("PERSIST_DIR", BASE_DIR / "chroma_db"))
    DB_PATH = Path(os.getenv("DB_PATH", STORAGE_DIR / "app.db"))
    UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", STORAGE_DIR / "uploads"))
    BACKUP_DIR = Path(os.getenv("BACKUP_DIR", BASE_DIR / "backups"))
    MARKDOWN_DIR = Path(os.getenv("MARKDOWN_DIR", STORAGE_DIR / "markdown"))
    PARSE_CACHE_DIR = os.getenv("PARSE_CACHE_DIR", ".parse_cache")
    MODEL_CACHE_DIR = Path(os.getenv("MODEL_CACHE_DIR", BASE_DIR / ".model_cache"))
    MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "20"))
    MAX_PARSE_PAGES = int(os.getenv("MAX_PARSE_PAGES", "50"))
    MAX_UPLOADED_DOCS = int(os.getenv("MAX_UPLOADED_DOCS", "20"))
    MEMORY_LIMIT_MB = int(os.getenv("MEMORY_LIMIT_MB", "2048"))
    CONCURRENT_CONVERSIONS = 1
    LLAMA_CLOUD_API_KEY = os.getenv("LLAMA_CLOUD_API_KEY", "").strip().strip("\"'").strip()
    PARSER_MODE = os.getenv("PARSER_MODE", "auto").strip().lower()
    if PARSER_MODE not in {"auto", "markitdown", "llamaparse"}:
        PARSER_MODE = "auto"

TEST_DATA_DIR = BASE_DIR / "tests" / "data"
RECONCILE_STALE_MINUTES = int(os.getenv("RECONCILE_STALE_MINUTES", "10"))
CONVERT_TIMEOUT_S = int(os.getenv("CONVERT_TIMEOUT_S", "60"))
CONVERT_MAX_CHARS = int(os.getenv("CONVERT_MAX_CHARS", "2000000"))

COHERE_MODEL = os.getenv("COHERE_MODEL", "command-a-03-2025").strip()
EMBED_MODEL = os.getenv(
    "EMBED_MODEL",
    "BAAI/bge-small-en-v1.5"
    if FREE_EMBED_BACKEND == "fastembed"
    else "cohere/embed-v4.0",
).strip()

CHUNK_SIZE = 800
CHUNK_OVERLAP = 100
RETRIEVER_K = 4
COLLECTION_NAME = "rag"
HISTORY_TURNS = 4
SUPPORTED_EXTENSIONS = {".pdf", ".txt", ".md"}
PARSE_EXTS = {".pdf", ".docx", ".pptx", ".xlsx"}
MARKITDOWN_EXTS = {
    ".pdf",
    ".docx",
    ".pptx",
    ".xlsx",
    ".html",
    ".htm",
    ".csv",
    ".json",
    ".xml",
}
MARKDOWN_EXTS = PARSE_EXTS | {".html", ".htm", ".csv", ".json", ".xml"}
UPLOAD_EXTENSIONS = PARSE_EXTS | MARKITDOWN_EXTS | {".md", ".txt"}
PARSE_TIER = "cost_effective"

SEED_DOCS_DIR = BASE_DIR / "demo_docs"
FREE_SEED_FILES = tuple(
    sorted(
        path.name
        for path in SEED_DOCS_DIR.iterdir()
        if path.is_file() and path.suffix.lower() in {".md", ".txt"}
    )
) if SEED_DOCS_DIR.is_dir() else ()


def choose_backend(
    ext: str, pages: int | None = None, api_key: str | None = None
) -> str:
    """Pick a parser backend; md/txt keep the existing local loader."""
    ext = ext.lower()
    if ext in (".md", ".txt"):
        return "local"
    if FREE_PROFILE:
        return "markitdown" if ext in MARKITDOWN_EXTS else "local"
    if PARSER_MODE == "markitdown":
        return "markitdown" if ext in MARKITDOWN_EXTS else "local"
    if PARSER_MODE == "llamaparse":
        return "llamaparse" if ext in MARKITDOWN_EXTS else "local"
    if ext in MARKITDOWN_EXTS - {".pdf"}:
        return "markitdown"
    if ext == ".pdf":
        key = LLAMA_CLOUD_API_KEY if api_key is None else api_key
        if key and (pages is None or pages <= MAX_PARSE_PAGES):
            return "llamaparse"
        return "markitdown"
    return "local"


def require_api_key() -> str:
    """Return the cleaned Cohere key or fail fast."""
    key = os.getenv("COHERE_API_KEY", "").strip().strip("\"'").strip()
    if not key:
        raise RuntimeError("COHERE_API_KEY missing")
    return key


@cache_resource(show_spinner=False)
def get_llm():
    """Create the Cohere chat model once per process."""
    from langchain_cohere import ChatCohere

    return ChatCohere(
        cohere_api_key=require_api_key(),
        model=COHERE_MODEL,
        temperature=0,
    )


@cache_resource(show_spinner=False)
def get_embeddings():
    """Create the process-wide embedding model."""
    if FREE_PROFILE and FREE_EMBED_BACKEND == "fastembed":
        from src.free_embeddings import FastEmbedEmbeddings

        with perf.span("embedding_load", EMBED_MODEL):
            return FastEmbedEmbeddings(
                model_name=EMBED_MODEL,
                cache_dir=MODEL_CACHE_DIR,
                batch_size=16,
            )
    if FREE_PROFILE and FREE_EMBED_BACKEND == "cohere":
        from langchain_cohere import CohereEmbeddings

        with perf.span("embedding_load", EMBED_MODEL):
            return CohereEmbeddings(
                model="embed-v4.0",
                cohere_api_key=require_api_key(),
            )
    from langchain_huggingface import HuggingFaceEmbeddings

    with perf.span("embedding_load", EMBED_MODEL):
        return HuggingFaceEmbeddings(
            model_name=EMBED_MODEL,
            model_kwargs={"device": "cpu"},
            encode_kwargs={"normalize_embeddings": True},
        )
