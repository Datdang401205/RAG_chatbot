"""Compare cached LlamaParse and local MarkItDown retrieval quality.

Retrieval only: no Cohere calls and no new LlamaParse API calls.
LlamaParse is read exclusively from .parse_cache; uncached PDFs are
MarkItDown-only and reported as n/a on the LlamaParse side.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from langchain_chroma import Chroma
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from eval import run_eval as eval_run
from src import config, ingest, parser
from src.config import EMBED_MODEL, get_embeddings

KS = (1, 3, 4, 6)
EVAL_DIR = ROOT / "eval"
PAPERS = ROOT / "papers"
CACHE_SOURCE = ROOT / ".parse_cache"


def _make_q3_pdf(path: Path) -> None:
    pdf = canvas.Canvas(str(path), pagesize=letter)
    pdf.drawString(72, 720, "Q3 2026 Sales Report")
    pdf.drawString(72, 695, "| Region | Revenue |")
    pdf.drawString(72, 680, "| --- | --- |")
    pdf.drawString(72, 665, "| DACH | 3,045 |")
    pdf.drawString(72, 650, "| Benelux | declined |")
    pdf.showPage()
    pdf.drawString(72, 720, "Enterprise monthly churn: 0.8 percent")
    pdf.drawString(72, 700, "Biggest deal of the quarter: Hartmann")
    pdf.save()


def _cases() -> list[dict]:
    hard = eval_run.load_dataset(EVAL_DIR / "dataset_hard.jsonl")
    selected = [case for case in hard if "h27" <= case["id"] <= "h38"]
    pdf_cases = eval_run.load_dataset(EVAL_DIR / "dataset.jsonl")
    selected.extend(
        case
        for case in pdf_cases
        if any(str(src).lower().endswith(".pdf") for src in case.get("expect_sources") or [])
    )
    return selected


def _sha(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def _fmt(value: float | int | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.3f}" if isinstance(value, float) else str(value)


class AppEnv:
    """Point ingestion/retrieval at temporary paths for one backend run."""

    def __init__(self, data: Path, persist: Path, cache: Path, mode: str, key: str):
        self.data = data
        self.persist = persist
        self.cache = cache
        self.mode = mode
        self.key = key
        self.saved = {}

    def __enter__(self):
        self.data.mkdir(parents=True, exist_ok=True)
        (self.data / "uploads").mkdir(parents=True, exist_ok=True)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.persist.mkdir(parents=True, exist_ok=True)
        targets = [
            (config, "DATA_DIR", self.data),
            (config, "UPLOAD_DIR", self.data / "uploads"),
            (config, "PARSER_MODE", self.mode),
            (config, "LLAMA_CLOUD_API_KEY", self.key),
            (ingest, "DATA_DIR", self.data),
            (ingest, "PERSIST_DIR", self.persist),
            (ingest, "COLLECTION_NAME", f"rag_{self.mode}"),
            (parser, "CACHE_DIR", self.cache),
            (parser, "LLAMA_CLOUD_API_KEY", self.key),
            (eval_run, "DATA_DIR", self.data),
        ]
        for module, name, value in targets:
            self.saved[(module, name)] = getattr(module, name)
            setattr(module, name, value)
        return self

    def __exit__(self, *exc):
        for (module, name), value in reversed(self.saved.items()):
            setattr(module, name, value)
        return False


def _build_index(data: Path, persist: Path, cache: Path, mode: str, key: str) -> tuple[dict, float]:
    with AppEnv(data, persist, cache, mode, key):
        started = time.perf_counter()
        stats = ingest.ingest(reset=True)
        elapsed = time.perf_counter() - started
    return stats, elapsed


def _retrieve(persist: Path, mode: str, cases: list[dict]) -> dict:
    with AppEnv(persist.parent / "data", persist, persist.parent / "cache", mode, ""):
        store = Chroma(
            collection_name=f"rag_{mode}",
            persist_directory=str(persist),
            embedding_function=get_embeddings(),
            collection_metadata={"embed_model": EMBED_MODEL},
        )
        return eval_run.run_retrieval(store, cases, KS)


def main() -> int:
    parser_cli = argparse.ArgumentParser(description=__doc__)
    parser_cli.add_argument(
        "--temp-root",
        type=Path,
        default=None,
        help="Optional temp directory; defaults to a TemporaryDirectory.",
    )
    args = parser_cli.parse_args()

    cases = _cases()
    if not cases:
        print("No PDF evaluation cases found.")
        return 1

    temp = tempfile.TemporaryDirectory(dir=args.temp_root) if args.temp_root else None
    root = Path(temp.name) if temp else Path(tempfile.mkdtemp(prefix="parser-bench-"))
    try:
        llama_data = root / "llama" / "data"
        md_data = root / "markitdown" / "data"
        for path in (llama_data, md_data):
            path.mkdir(parents=True, exist_ok=True)

        sources = {Path(src).name for case in cases for src in case.get("expect_sources") or []}
        for name in sorted(sources):
            src = PAPERS / name
            if src.is_file():
                shutil.copy2(src, llama_data / name)
                shutil.copy2(src, md_data / name)

        q3 = PAPERS / "q3_sales_report.pdf"
        if "q3_sales_report.pdf" in sources and not (md_data / "q3_sales_report.pdf").exists():
            _make_q3_pdf(md_data / "q3_sales_report.pdf")
            print("note: q3_sales_report.pdf is a generated local fixture (no cached LlamaParse parse).")

        llama_cache = root / "llama" / "cache"
        for name in sorted(sources):
            src = PAPERS / name
            if not src.is_file():
                continue
            digest = _sha(src)
            cached = CACHE_SOURCE / f"{digest}.json"
            current = CACHE_SOURCE / f"{digest}.llamaparse.json"
            source_cache = current if current.is_file() else cached
            if source_cache.is_file():
                llama_cache.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_cache, llama_cache / f"{digest}.llamaparse.json")

        llama_cases = [
            case
            for case in cases
            if all((llama_data / src).is_file() for src in case.get("expect_sources") or [])
        ]

        runs = {
            "llama_cached": {
                "stats": _build_index(
                    llama_data,
                    root / "llama" / "persist",
                    llama_cache,
                    "llamaparse",
                    "cached-only",
                ),
                "persist": root / "llama" / "persist",
                "backend": "llamaparse",
                "cases": llama_cases,
            },
            "markitdown": {
                "stats": _build_index(
                    md_data,
                    root / "markitdown" / "persist",
                    root / "markitdown" / "cache",
                    "markitdown",
                    "",
                ),
                "persist": root / "markitdown" / "persist",
                "backend": "markitdown",
                "cases": cases,
            },
        }

        rows = []
        for name, run in runs.items():
            strict = _retrieve(run["persist"], run["backend"], run["cases"])
            loose = _retrieve(
                run["persist"],
                run["backend"],
                [dict(case, expect_page=None) for case in run["cases"]],
            )
            run["strict"] = strict
            stats, elapsed = run["stats"]
            metrics = strict["metrics"]
            rows.append(
                (
                    name,
                    len(run["cases"]),
                    _fmt(metrics.get("hit@1")),
                    _fmt(metrics.get("hit@3")),
                    _fmt(metrics.get("hit@4")),
                    _fmt(loose["metrics"].get("hit@4")),
                    _fmt(metrics.get("mrr@4")),
                    _fmt(metrics.get("page_hit@4")),
                    stats["chunks"],
                    f"{elapsed:.1f}s",
                )
            )

        header = (
            "backend", "cases", "hit@1", "hit@3", "hit@4", "hit@4*", "mrr@4",
            "page@4", "chunks", "ingest",
        )
        widths = [max(len(str(row[i])) for row in [header, *rows]) for i in range(len(header))]
        print("\nRetrieval comparison (temporary Chroma indexes; no LLM calls)")
        print("  ".join(str(value).ljust(widths[i]) for i, value in enumerate(header)))
        print("  ".join("-" * width for width in widths))
        for row in rows:
            print("  ".join(str(value).ljust(widths[i]) for i, value in enumerate(row)))
        print("* hit@4 ignores page metadata (MarkItDown PDFs have no real page numbers).")

        skipped = runs["markitdown"]["strict"]["skipped"]
        print(f"\nMarkItDown skipped cases: {len(skipped)}")
        for item in skipped:
            print(f"  - {item['id']}: {item['reason']}")
        print(f"LlamaParse used only cached parses for {len(llama_cases)} of {len(cases)} cases.")
        print(f"Temporary indexes: {root}")
        return 0
    finally:
        if temp:
            temp.cleanup()
        else:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
