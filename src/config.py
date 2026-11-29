"""Environment and shared constants."""

import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from src import perf

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"

load_dotenv(ENV_PATH, override=True)

STORAGE_DIR = Path(os.getenv("STORAGE_DIR", BASE_DIR / "storage"))
DATA_DIR = Path(os.getenv("DATA_DIR", STORAGE_DIR / "uploads"))
PERSIST_DIR = Path(os.getenv("PERSIST_DIR", BASE_DIR / "chroma_db"))
DB_PATH = Path(os.getenv("DB_PATH", STORAGE_DIR / "app.db"))
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", STORAGE_DIR / "uploads"))
TEST_DATA_DIR = BASE_DIR / "tests" / "data"
BACKUP_DIR = Path(os.getenv("BACKUP_DIR", BASE_DIR / "backups"))
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "20"))
MAX_PARSE_PAGES = int(os.getenv("MAX_PARSE_PAGES", "50"))
RECONCILE_STALE_MINUTES = int(os.getenv("RECONCILE_STALE_MINUTES", "10"))
CONVERT_TIMEOUT_S = int(os.getenv("CONVERT_TIMEOUT_S", "60"))
CONVERT_MAX_CHARS = int(os.getenv("CONVERT_MAX_CHARS", "2000000"))

LLAMA_CLOUD_API_KEY = os.getenv("LLAMA_CLOUD_API_KEY", "").strip().strip("\"'").strip()

COHERE_MODEL = os.getenv("COHERE_MODEL", "command-a-03-2025").strip()
EMBED_MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5").strip()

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
PARSE_CACHE_DIR = ".parse_cache"
PARSE_TIER = "cost_effective"
MARKDOWN_DIR = Path(os.getenv("MARKDOWN_DIR", STORAGE_DIR / "markdown"))
PARSER_MODE = os.getenv("PARSER_MODE", "auto").strip().lower()
if PARSER_MODE not in {"auto", "markitdown", "llamaparse"}:
    PARSER_MODE = "auto"


def choose_backend(
    ext: str, pages: int | None = None, api_key: str | None = None
) -> str:
    """Pick a parser backend; md/txt keep the existing local loader."""
    ext = ext.lower()
    if ext in (".md", ".txt"):
        return "local"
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


@st.cache_resource(show_spinner=False)
def get_llm():
    """Create the Cohere chat model once per process."""
    from langchain_cohere import ChatCohere

    return ChatCohere(
        cohere_api_key=require_api_key(),
        model=COHERE_MODEL,
        temperature=0,
    )


@st.cache_resource(show_spinner=False)
def get_embeddings():
    """Create the local HuggingFace embedding model once per process."""
    from langchain_huggingface import HuggingFaceEmbeddings

    with perf.span("embedding_load", EMBED_MODEL):
        return HuggingFaceEmbeddings(
            model_name=EMBED_MODEL,
            model_kwargs={"device": "cpu"},
            encode_kwargs={"normalize_embeddings": True},
        )
