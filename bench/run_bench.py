"""Benchmark suite for the RAG chatbot."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import random
import re
import shutil
import statistics
import subprocess
import sys
import gc
import site
import socket
import threading
import tempfile
import time
import traceback
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

# Ensure repo root on path when run as module/script.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

import psutil
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.messages import AIMessage, HumanMessage
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from eval.matcher import is_refusal, matches_all, matches_any
from eval.run_eval import _score_case, case_available, load_dataset
from src import config as app_config
from src.chain import build_answer_chain, format_docs
from src.config import (
    BASE_DIR,
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    COLLECTION_NAME,
    DATA_DIR,
    EMBED_MODEL,
    PARSE_EXTS,
    RETRIEVER_K,
    SUPPORTED_EXTENSIONS,
    TEST_DATA_DIR,
)
from src.parser import cache_path, parse_to_documents

BENCH_DIR = Path(__file__).resolve().parent
REPORTS_DIR = BENCH_DIR / "reports"
BASELINE_PATH = BENCH_DIR / "baseline_parsers.json"
LEGACY_BASELINE_PATH = BENCH_DIR / "baseline.json"
CONFIG_PATH = BENCH_DIR / "bench_config.json"
MEASUREMENTS_PATH = BENCH_DIR / "parser_measurements.json"
DEFAULT_DATASETS = [ROOT / "eval" / "dataset.jsonl", ROOT / "eval" / "dataset_hard.jsonl"]
PARSE_CACHE_DIR = ROOT / ".parse_cache"
EXPECTED_STRINGS = ("468.9", "55.9", "142", "0.34", "3,045", "0.8%")
NETWORK_STATE = {"allowed": False, "blocks": 0, "measure_llama": False}
CALL_COUNTERS = {"cohere": 0, "llamaparse": 0, "llamaparse_pages": 0}
CONTENTION_PEAK = {"mb": 0.0}


def load_config(path: Path = CONFIG_PATH) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("sweep", {})
    data.setdefault("thresholds", {})
    sw = data["sweep"]
    sw.setdefault("chunk_size", [400, 800, 1200])
    sw.setdefault("chunk_overlap", [50, 100, 200])
    sw.setdefault("embedding_model", ["BAAI/bge-small-en-v1.5", "BAAI/bge-base-en-v1.5"])
    sw.setdefault("k", [3, 4, 6])
    th = data["thresholds"]
    th.setdefault("retrieval_p95_ms_k4_max", 150)
    th.setdefault("hit_at_4_hard_min", 0.85)
    th.setdefault("e2e_total_p95_s_max", 8.0)
    th.setdefault("latency_regression_pct_max", 10.0)
    th.setdefault("hit_at_4_regression_max", 0.03)
    th.setdefault("convert_50p_warm_s_max", 30.0)
    th.setdefault("ingest_peak_rss_pct_limit_max", 85.0)
    th.setdefault("retrieval_p95_during_ingest_ratio_max", 3.0)
    th.setdefault("rss_drift_pct_max", 10.0)
    data.setdefault("parser_thresholds", {})
    pt = data["parser_thresholds"]
    for key in ("convert_50p_warm_s_max", "ingest_peak_rss_pct_limit_max", "retrieval_p95_during_ingest_ratio_max", "rss_drift_pct_max"):
        pt.setdefault(key, th[key])
    data.setdefault("cost", {})
    cost = data["cost"]
    cost.setdefault("questions_per_day", 200)
    cost.setdefault("memory_limit_mb", int(os.getenv("MEMORY_LIMIT_MB", "2048")))
    cost.setdefault(
        "scenario",
        {
            "docs": 100,
            "types": {
                "pdf": {"share": 0.4, "avg_pages": 12},
                "docx": {"share": 0.3, "avg_pages": 8},
                "pptx": {"share": 0.2, "avg_pages": 20},
                "xlsx": {"share": 0.1, "avg_pages": 6},
            },
        },
    )
    return data


def ts_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot_dir(path: Path) -> dict:
    snap = {}
    if not path.exists():
        return snap
    for p in sorted(path.rglob("*")):
        if p.is_file():
            rel = str(p.relative_to(path))
            st = p.stat()
            snap[rel] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "sha256": file_hash(p)}
    return snap


def assert_unchanged(name: str, before: dict, after: dict) -> None:
    if before != after:
        raise RuntimeError(f"{name} changed during benchmark")


def git_commit() -> str | None:
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False)
        if r.returncode == 0:
            return r.stdout.strip()
    except Exception:
        return None
    return None


def pkg_version(name: str) -> str | None:
    try:
        from importlib.metadata import version
        return version(name)
    except Exception:
        return None


def system_meta(config: dict, datasets: list[Path]) -> dict:
    cpu = platform.processor() or platform.machine() or "unknown"
    try:
        cpu_freq = psutil.cpu_freq()
        freq = f"{cpu_freq.current:.0f}MHz" if cpu_freq else None
    except Exception:
        freq = None
    return {
        "timestamp_utc": ts_utc(),
        "os": platform.platform(),
        "cpu": cpu,
        "cpu_freq": freq,
        "cpu_cores_physical": psutil.cpu_count(logical=False),
        "cpu_cores_logical": psutil.cpu_count(logical=True),
        "ram_gb": round(psutil.virtual_memory().total / (1024 ** 3), 2),
        "memory_limit_mb": int(os.getenv("MEMORY_LIMIT_MB", "2048")),
        "python": sys.version.split()[0],
        "versions": {
            "markitdown": pkg_version("markitdown"),
            "pdfminer.six": pkg_version("pdfminer.six"),
            "mammoth": pkg_version("mammoth"),
            "python-pptx": pkg_version("python-pptx"),
            "openpyxl": pkg_version("openpyxl"),
            "pandas": pkg_version("pandas"),
            "torch": pkg_version("torch"),
            "sentence-transformers": pkg_version("sentence-transformers"),
            "chromadb": pkg_version("chromadb"),
            "langchain": pkg_version("langchain"),
            "langchain-cohere": pkg_version("langchain-cohere"),
        },
        "embedding_model": config.get("embedding_model", EMBED_MODEL),
        "chunk_size": config.get("chunk_size", CHUNK_SIZE),
        "chunk_overlap": config.get("chunk_overlap", CHUNK_OVERLAP),
        "k": config.get("k", RETRIEVER_K),
        "git_commit": git_commit(),
        "datasets": [{"path": str(p), "sha256": file_hash(p)} for p in datasets if p.exists()],
    }


def dir_size_mb(path: Path) -> float:
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            total += p.stat().st_size
    return total / (1024 * 1024)


def rss_mb() -> float:
    return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)


def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    vals = sorted(values)
    if len(vals) == 1:
        return float(vals[0])
    idx = (len(vals) - 1) * p / 100.0
    lo = int(idx)
    hi = min(lo + 1, len(vals) - 1)
    return float(vals[lo] + (vals[hi] - vals[lo]) * (idx - lo))


def stats(values: list[float]) -> dict:
    if not values:
        return {"median": None, "min": None, "max": None}
    return {"median": float(statistics.median(values)), "min": float(min(values)), "max": float(max(values))}

def list_ingest_files() -> list[Path]:
    exts = SUPPORTED_EXTENSIONS | PARSE_EXTS
    return sorted(p for p in DATA_DIR.rglob("*") if p.is_file() and p.suffix.lower() in exts and not p.name.startswith("TEST_"))


def load_doc_for_bench(path: Path, warnings: list[str]) -> tuple[list[Document], float]:
    t0 = time.perf_counter()
    if path.suffix.lower() in PARSE_EXTS:
        if not cache_path(path).exists():
            warnings.append(f"skip {path.name}: parse cache missing")
            return [], time.perf_counter() - t0
        docs = parse_to_documents(path)
        return docs, time.perf_counter() - t0
    text = path.read_text(encoding="utf-8", errors="ignore")
    dt = time.perf_counter() - t0
    if not text.strip():
        return [], dt
    return [Document(page_content=text, metadata={"source": path.name})], dt


def split_docs(docs: list[Document], markdown: bool, chunk_size: int, chunk_overlap: int) -> list[Document]:
    if markdown:
        header_splitter = MarkdownHeaderTextSplitter(headers_to_split_on=[("#", "h1"), ("##", "h2"), ("###", "h3")])
        hd = []
        for doc in docs:
            for chunk in header_splitter.split_text(doc.page_content):
                chunk.metadata.update(doc.metadata)
                hd.append(chunk)
        docs = hd
    splitter = RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    return splitter.split_documents(docs)


def _chunk_id(chunk: Document, index: int) -> str:
    source = chunk.metadata.get("source", "unknown")
    page = chunk.metadata.get("page", 0)
    raw = f"{source}|{page}|{index}|{chunk.page_content}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _release_chroma(store):
    try:
        client = getattr(store, "_client", None)
        if client is not None and hasattr(client, "close"):
            client.close()
        elif client is not None and hasattr(client, "clear_system_cache"):
            client.clear_system_cache()
    except Exception:
        pass
    gc.collect()


def build_index(persist_dir: Path, files: list[Path], emb_model: str, chunk_size: int, chunk_overlap: int, warnings: list[str], progress=None):
    from langchain_huggingface import HuggingFaceEmbeddings
    t_load_model0 = time.perf_counter()
    embeddings = HuggingFaceEmbeddings(model_name=emb_model, model_kwargs={"device": "cpu"}, encode_kwargs={"normalize_embeddings": True})
    load_model_s = time.perf_counter() - t_load_model0

    store = Chroma(collection_name=COLLECTION_NAME, persist_directory=str(persist_dir), embedding_function=embeddings, collection_metadata={"embed_model": emb_model})
    load_s = parse_s = split_s = embed_s = write_s = 0.0
    total_chunks = 0
    files_ok = 0
    # warm up embedding model for fair first-embed measurement outside this? we'll report separately
    t_first = time.perf_counter()
    embeddings.embed_query("warmup")
    first_embed_s = time.perf_counter() - t_first

    for i, path in enumerate(files, 1):
        docs, dt = load_doc_for_bench(path, warnings)
        is_parse = path.suffix.lower() in PARSE_EXTS
        if is_parse:
            parse_s += dt
        else:
            load_s += dt
        if not docs:
            if progress: progress(i, len(files), path.name)
            continue
        t0 = time.perf_counter()
        chunks = split_docs(docs, is_parse, chunk_size, chunk_overlap)
        split_s += time.perf_counter() - t0
        if not chunks:
            if progress: progress(i, len(files), path.name)
            continue
        ids = [_chunk_id(c, j) for j, c in enumerate(chunks)]
        texts = [c.page_content for c in chunks]
        metas = [c.metadata for c in chunks]
        t0 = time.perf_counter()
        vectors = embeddings.embed_documents(texts)
        embed_s += time.perf_counter() - t0
        t0 = time.perf_counter()
        store._collection.add(ids=ids, embeddings=vectors, documents=texts, metadatas=metas)
        write_s += time.perf_counter() - t0
        total_chunks += len(chunks)
        files_ok += 1
        if progress: progress(i, len(files), path.name)

    return {
        "store": store,
        "embeddings": embeddings,
        "load_model_s": load_model_s,
        "first_embed_s": first_embed_s,
        "load_s": load_s,
        "parse_s": 0.0,  # cache-hit parse is inside load for cached docs; tracked as load
        "split_s": split_s,
        "embed_s": embed_s,
        "write_s": write_s,
        "total_s": load_model_s + load_s + parse_s + split_s + embed_s + write_s,
        "chunks": total_chunks,
        "files": files_ok,
        "index_mb": dir_size_mb(persist_dir),
        "peak_rss_mb": rss_mb(),
    }

def suite_ingest(runs: int) -> dict:
    files = list_ingest_files()
    warnings = []
    run_rows = []
    for r in range(runs):
        td_obj = tempfile.TemporaryDirectory(prefix="bench_ingest_")
        td = Path(td_obj.name)
        try:
            t0 = time.perf_counter()
            res = build_index(td, files, EMBED_MODEL, CHUNK_SIZE, CHUNK_OVERLAP, warnings)
            res["wall_s"] = time.perf_counter() - t0
            _release_chroma(res.get("store"))
            res.pop("store", None)
            res.pop("embeddings", None)
            run_rows.append(res)
        finally:
            gc.collect()
            try:
                td_obj.cleanup()
            except Exception:
                pass
    def med(key):
        vals = [row[key] for row in run_rows]
        return {"median": float(statistics.median(vals)), "min": float(min(vals)), "max": float(max(vals))}
    chunks = run_rows[0]["chunks"] if run_rows else 0
    embed_med = statistics.median([r["embed_s"] for r in run_rows]) if run_rows else 0
    total_med = statistics.median([r["total_s"] for r in run_rows]) if run_rows else 0
    for row in run_rows:
        row.pop("store", None)
        row.pop("embeddings", None)
    return {
        "suite": "ingest",
        "runs": runs,
        "files": run_rows[0]["files"] if run_rows else 0,
        "chunks": chunks,
        "warnings": sorted(set(warnings)),
        "metrics": {
            "total_s": med("total_s"),
            "load_model_s": med("load_model_s"),
            "first_embed_s": med("first_embed_s"),
            "load_s": med("load_s"),
            "parse_s": med("parse_s"),
            "split_s": med("split_s"),
            "embed_s": med("embed_s"),
            "write_s": med("write_s"),
            "chunks_per_s": round(chunks / total_med, 2) if total_med else None,
            "embed_chunks_per_s": round(chunks / embed_med, 2) if embed_med else None,
            "index_mb": med("index_mb"),
            "peak_rss_mb": med("peak_rss_mb"),
        },
    }

def load_all_cases(dataset_paths: list[Path]) -> list[dict]:
    cases = []
    seen = set()
    for p in dataset_paths:
        for c in load_dataset(p):
            if c["id"] in seen:
                c = dict(c); c["id"] = f"{p.stem}:{c['id']}"
            seen.add(c["id"])
            c = dict(c); c["_dataset"] = p.name
            cases.append(c)
    return cases


def retrieval_cases(dataset_paths: list[Path]) -> list[dict]:
    cases = []
    for c in load_all_cases(dataset_paths):
        if c.get("must_refuse") or c.get("type") == "oos":
            continue
        if not (c.get("expect_sources") or []):
            continue
        ok, _ = case_available(c)
        if ok:
            cases.append(c)
    return cases


def relevant_chunk(chunk: dict, case: dict) -> bool:
    names = {Path(n).name.lower() for n in case.get("expect_sources") or []}
    if Path(chunk.get("source", "")).name.lower() not in names:
        return False
    page = case.get("expect_page")
    if page is None:
        return True
    if chunk.get("page") is None:
        return False
    return str(chunk.get("page")).strip() == str(page).strip()


def query_with_timing(store: Chroma, embeddings, question: str, k: int) -> tuple[list[dict], float, float]:
    t0 = time.perf_counter()
    qvec = embeddings.embed_query(question)
    embed_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    res = store._collection.query(query_embeddings=[qvec], n_results=k, include=["documents", "metadatas", "distances"])
    search_s = time.perf_counter() - t0
    chunks = []
    docs = (res.get("documents") or [[]])[0]
    metas = (res.get("metadatas") or [[]])[0]
    dists = (res.get("distances") or [[]])[0]
    for doc, meta, dist in zip(docs, metas, dists):
        meta = meta or {}
        raw = float(dist)
        sim = max(0.0, min(1.0, 1.0 - raw / 2.0))
        chunks.append({"source": Path(meta.get("source", "unknown")).name, "page": meta.get("page"), "score": sim, "distance": raw, "text": doc or ""})
    return chunks, embed_s, search_s


def eval_retrieval_metrics(cases: list[dict], store: Chroma, embeddings, k: int):
    hits = mrr = 0.0
    page_hits = page_n = 0
    gaps = []
    latencies = []
    for case in cases:
        chunks, e_s, s_s = query_with_timing(store, embeddings, case["question"], k)
        latencies.append((e_s + s_s) * 1000)
        ranks = [i + 1 for i, c in enumerate(chunks) if relevant_chunk(c, case)]
        if ranks:
            hits += 1
            mrr += 1.0 / ranks[0]
        if case.get("expect_page") is not None:
            page_n += 1
            if any(relevant_chunk(c, case) for c in chunks):
                page_hits += 1
        rel_scores = [c["score"] for c in chunks if relevant_chunk(c, case)]
        irr_scores = [c["score"] for c in chunks if not relevant_chunk(c, case)]
        if rel_scores and irr_scores:
            gaps.append(max(rel_scores) - max(irr_scores))
    n = len(cases)
    return {
        "n": n,
        "hit_at_k": hits / n if n else None,
        "mrr": mrr / n if n else None,
        "page_hit": page_hits / page_n if page_n else None,
        "page_n": page_n,
        "top1_score_gap": float(statistics.mean(gaps)) if gaps else None,
        "avg_latency_ms": float(statistics.mean(latencies)) if latencies else None,
    }

def suite_retrieval(dataset_paths: list[Path], runs: int) -> dict:
    cases = retrieval_cases(dataset_paths)
    warnings = []
    td_obj = tempfile.TemporaryDirectory(prefix="bench_retr_")
    td = Path(td_obj.name)
    try:
        idx = build_index(td, list_ingest_files(), EMBED_MODEL, CHUNK_SIZE, CHUNK_OVERLAP, warnings)
        store, embeddings = idx["store"], idx["embeddings"]
        for c in cases[:5]:
            query_with_timing(store, embeddings, c["question"], 4)
        per_k = {}
        for k in [1, 3, 4, 6]:
            run_metrics = []
            embed_share = []
            for _ in range(runs):
                lat_ms = []
                e_share = []
                for case in cases:
                    _, e_s, s_s = query_with_timing(store, embeddings, case["question"], k)
                    total = e_s + s_s
                    lat_ms.append(total * 1000)
                    e_share.append((e_s / total) if total else 0.0)
                run_metrics.append(lat_ms)
                embed_share.extend(e_share)
            p50s = [pct(r, 50) for r in run_metrics]
            p95s = [pct(r, 95) for r in run_metrics]
            p99s = [pct(r, 99) for r in run_metrics]
            qps_vals = []
            for r in run_metrics:
                total_s = sum(r) / 1000.0
                qps_vals.append((len(r) / total_s) if total_s else None)
            per_k[str(k)] = {
                "p50_ms": float(statistics.median([x for x in p50s if x is not None])),
                "p95_ms": float(statistics.median([x for x in p95s if x is not None])),
                "p99_ms": float(statistics.median([x for x in p99s if x is not None])),
                "queries_per_s": float(statistics.median([x for x in qps_vals if x is not None])),
                "embed_share": float(statistics.mean(embed_share)) if embed_share else None,
                "search_share": float(1.0 - statistics.mean(embed_share)) if embed_share else None,
            }
        _release_chroma(store)
        result = {
            "suite": "retrieval",
            "runs": runs,
            "questions": len(cases),
            "datasets": [p.name for p in dataset_paths],
            "warnings": sorted(set(warnings)),
            "per_k": per_k,
        }
    finally:
        gc.collect()
        try:
            td_obj.cleanup()
        except Exception:
            pass
    return result

def _model_cached(model_name: str) -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache
        # check common config file
        res = try_to_load_from_cache(model_name, "config.json")
        return res is not None
    except Exception:
        # fallback: assume not cached
        return False


def suite_sweep(dataset_paths: list[Path], cfg: dict, no_download: bool) -> dict:
    sw = cfg["sweep"]
    cases = retrieval_cases(dataset_paths)
    hard_cases = retrieval_cases([p for p in dataset_paths if "hard" in p.name.lower()])
    all_rows = []
    warnings = []
    current = {"chunk_size": CHUNK_SIZE, "chunk_overlap": CHUNK_OVERLAP, "embedding_model": EMBED_MODEL}
    for emb_model in sw["embedding_model"]:
        if no_download and not _model_cached(emb_model):
            warnings.append(f"skip model {emb_model}: not cached and --no-download")
            continue
        if not _model_cached(emb_model):
            print(f"WARNING: embedding model {emb_model} not cached; may download.", file=sys.stderr)
        for chunk_size in sw["chunk_size"]:
            for overlap in sw["chunk_overlap"]:
                if overlap >= chunk_size:
                    continue
                td_obj = tempfile.TemporaryDirectory(prefix="bench_sweep_")
                td = Path(td_obj.name)
                try:
                    t0 = time.perf_counter()
                    idx = build_index(td, list_ingest_files(), emb_model, chunk_size, overlap, warnings)
                    ingest_s = time.perf_counter() - t0
                    store, embeddings = idx["store"], idx["embeddings"]
                    for k in sw["k"]:
                        m = eval_retrieval_metrics(cases, store, embeddings, k)
                        hard_m = eval_retrieval_metrics(hard_cases, store, embeddings, k) if hard_cases else {}
                        all_rows.append({
                            "chunk_size": chunk_size, "chunk_overlap": overlap, "embedding_model": emb_model, "k": k,
                            "hit_at_k": m["hit_at_k"], "mrr": m["mrr"], "page_hit": m["page_hit"],
                            "hit_at_k_hard": hard_m.get("hit_at_k"), "mrr_hard": hard_m.get("mrr"),
                            "top1_score_gap": m["top1_score_gap"], "index_mb": idx["index_mb"],
                            "ingest_s": ingest_s, "avg_retrieval_ms": m["avg_latency_ms"],
                            "chunks": idx["chunks"], "is_current": (chunk_size==current["chunk_size"] and overlap==current["chunk_overlap"] and emb_model==current["embedding_model"] and k==RETRIEVER_K),
                        })
                    _release_chroma(store)
                finally:
                    gc.collect()
                    try:
                        td_obj.cleanup()
                    except Exception:
                        pass
    def sort_key(r):
        h4 = r["hit_at_k"] if r["k"] == 4 else -1
        return (-(h4 if h4 is not None else -1), -(r["mrr"] or -1), r["avg_retrieval_ms"] or 1e9)
    # rank by hit@4/mrr among k==4 rows; also report all
    k4 = [r for r in all_rows if r["k"] == 4]
    k4_sorted = sorted(k4, key=sort_key)
    for i, r in enumerate(k4_sorted, 1):
        r["rank_k4"] = i
    rank_lookup = {(r["chunk_size"],r["chunk_overlap"],r["embedding_model"]): r.get("rank_k4") for r in k4_sorted}
    for r in all_rows:
        r["rank_k4"] = rank_lookup.get((r["chunk_size"],r["chunk_overlap"],r["embedding_model"]))
    all_rows_sorted = sorted(all_rows, key=lambda r: (r.get("rank_k4") or 9999, r["k"]))
    return {"suite": "sweep", "datasets": [p.name for p in dataset_paths], "questions": len(cases), "warnings": sorted(set(warnings)), "rows": all_rows_sorted, "top5_k4": k4_sorted[:5]}

E2E_TYPES = ["fact", "calc", "multi", "followup", "table", "trap", "oos"]


def stratified_select(cases: list[dict], max_total: int, per_type: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    by_type = defaultdict(list)
    for c in cases:
        by_type[c.get("type", "fact")].append(c)
    selected = []
    for t in E2E_TYPES:
        pool = list(by_type.get(t, []))
        rng.shuffle(pool)
        selected.extend(pool[:per_type])
    # fill remaining with other types deterministically
    if len(selected) < max_total:
        rest = [c for c in cases if c not in selected]
        rng.shuffle(rest)
        selected.extend(rest[: max_total - len(selected)])
    # deterministic order by type then id
    selected = selected[:max_total]
    selected.sort(key=lambda c: (E2E_TYPES.index(c.get("type","fact")) if c.get("type") in E2E_TYPES else 99, c.get("id","")))
    return selected


def _history_messages(history):
    msgs = []
    for item in history or []:
        if isinstance(item, dict):
            role, content = str(item.get("role","user")), str(item.get("content",""))
        else:
            role, content = "user", str(item)
        msgs.append(HumanMessage(content=content) if role == "user" else AIMessage(content=content))
    return msgs


def call_with_retry(fn, max_tries=6):
    delay = 2.0
    rate_events = []
    for attempt in range(max_tries):
        try:
            return fn(), rate_events
        except Exception as e:
            status = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
            msg = str(e).lower()
            is_429 = status == 429 or "429" in msg or "rate" in msg
            is_auth = status in (401, 404) or "401" in msg or "404" in msg or "unauthorized" in msg
            if is_auth:
                raise
            if is_429 and attempt < max_tries - 1:
                rate_events.append({"attempt": attempt + 1, "delay_s": delay})
                time.sleep(delay)
                delay = min(delay * 2, 30)
                continue
            raise
    raise RuntimeError("retry exhausted")

def suite_e2e(dataset_paths: list[Path], max_calls: int) -> dict:
    from src.config import get_llm, require_api_key
    require_api_key()
    cases = stratified_select(load_all_cases(dataset_paths), 30, 4, 42)
    warnings = []
    td_obj = tempfile.TemporaryDirectory(prefix="bench_e2e_")
    td = Path(td_obj.name)
    try:
        idx = build_index(td, list_ingest_files(), EMBED_MODEL, CHUNK_SIZE, CHUNK_OVERLAP, warnings)
        store, embeddings = idx["store"], idx["embeddings"]
        chain = build_answer_chain()
        used = 0
        rate_events = []
        results = []
        aborted = False
        abort_reason = None

        def do_call(payload):
            nonlocal used
            if used >= max_calls:
                raise BudgetExceeded("max calls reached")
            t0 = time.perf_counter()
            first_token_s = None
            chunks = []
            usage = {}
            for chunk in chain.stream(payload):
                if first_token_s is None:
                    first_token_s = time.perf_counter() - t0
                # chunk can be AIMessageChunk or str depending on chain; handle both
                content = getattr(chunk, "content", chunk)
                if isinstance(content, str):
                    chunks.append(content)
                elif isinstance(content, list):
                    for item in content:
                        if isinstance(item, str): chunks.append(item)
                        elif isinstance(item, dict) and "text" in item: chunks.append(str(item["text"]))
                # usage may appear on chunk
                meta = getattr(chunk, "usage_metadata", None) or {}
                if meta:
                    usage = meta
                rm = getattr(chunk, "response_metadata", None) or {}
                if rm.get("token_usage") or rm.get("usage"):
                    u = rm.get("token_usage") or rm.get("usage") or {}
                    usage = {"input_tokens": u.get("input_tokens", u.get("prompt_tokens")), "output_tokens": u.get("output_tokens", u.get("completion_tokens"))}
            total_s = time.perf_counter() - t0
            used += 1
            return {"answer": "".join(chunks), "ttft_s": first_token_s, "total_s": total_s, "usage": usage}

        # warmup
        if used < max_calls:
            try:
                warm_chunks,_,_ = query_with_timing(store, embeddings, "warmup", RETRIEVER_K)
                warm_ctx = format_docs([Document(page_content=c["text"], metadata={"source":c["source"],"page":c.get("page")}) for c in warm_chunks])
                _, ev = call_with_retry(lambda: do_call({"context": warm_ctx, "chat_history": [], "question": "Say ok."}))
                rate_events.extend(ev)
            except BudgetExceeded:
                aborted, abort_reason = True, "max calls reached during warmup"
            except Exception as e:
                status = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
                if status in (401,404):
                    return {"suite":"e2e","aborted":True,"abort_reason":f"auth/model error: {e}","results":[],"calls_used":used,"rate_limit_events":rate_events,"warnings":warnings}

        for case in cases:
            if used >= max_calls:
                aborted, abort_reason = True, "max calls reached"
                break
            ok, reason = case_available(case)
            if not ok:
                results.append({"id": case["id"], "type": case.get("type"), "skipped": reason})
                continue
            t0 = time.perf_counter()
            retrieved, e_s, s_s = query_with_timing(store, embeddings, case["question"], RETRIEVER_K)
            retrieval_ms = (e_s + s_s) * 1000
            docs = [Document(page_content=c["text"], metadata={"source":c["source"],"page":c.get("page")}) for c in retrieved]
            ctx = format_docs(docs)
            payload = {"context": ctx, "chat_history": _history_messages(case.get("history")), "question": case["question"]}
            try:
                out, ev = call_with_retry(lambda: do_call(payload))
                rate_events.extend(ev)
            except BudgetExceeded:
                aborted, abort_reason = True, "max calls reached"
                break
            except Exception as e:
                status = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
                if status in (401,404):
                    aborted, abort_reason = True, f"auth/model error: {e}"
                    break
                results.append({"id": case["id"], "type": case.get("type"), "error": str(e), "retrieval_ms": retrieval_ms})
                continue
            answer = out["answer"]
            score = _score_case(case, answer, retrieved, ctx)
            usage = out.get("usage") or {}
            in_tok = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
            out_tok = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
            total_s = out["total_s"] + (retrieval_ms/1000.0)  # include retrieval in total? measure end-to-end around retrieval+gen; generation already timed
            # better: total end-to-end = retrieval + generation stream
            gen_ms = out["total_s"] * 1000
            e2e_total_s = (retrieval_ms + gen_ms) / 1000.0
            results.append({
                "id": case["id"], "type": case.get("type"), "passed": score["passed"],
                "retrieval_ms": retrieval_ms, "generation_ms": gen_ms,
                "ttft_s": out.get("ttft_s"), "total_s": e2e_total_s,
                "input_tokens": in_tok, "output_tokens": out_tok,
                "error": None,
            })

        ok_results = [r for r in results if "total_s" in r and r.get("error") is None]
        ttfts = [r["ttft_s"] for r in ok_results if r.get("ttft_s") is not None]
        totals = [r["total_s"] for r in ok_results]
        in_toks = [r["input_tokens"] for r in ok_results]
        out_toks = [r["output_tokens"] for r in ok_results]
        by_type = {}
        for t in sorted({r.get("type") for r in ok_results}):
            rs = [r for r in ok_results if r.get("type")==t]
            by_type[t] = {"n": len(rs), "correctness": sum(1 for r in rs if r.get("passed"))/len(rs) if rs else None}
        _release_chroma(store)
        out = {
            "suite":"e2e", "selected": len(cases), "calls_used": used, "max_calls": max_calls,
            "aborted": aborted, "abort_reason": abort_reason, "rate_limit_events": rate_events,
            "warnings": sorted(set(warnings)),
            "metrics": {
                "ttft_p50_s": pct(ttfts,50), "ttft_p95_s": pct(ttfts,95),
                "total_p50_s": pct(totals,50), "total_p95_s": pct(totals,95),
                "avg_input_tokens": float(statistics.mean(in_toks)) if in_toks else None,
                "avg_output_tokens": float(statistics.mean(out_toks)) if out_toks else None,
                "max_input_tokens": max(in_toks) if in_toks else None,
                "max_output_tokens": max(out_toks) if out_toks else None,
                "correctness": sum(1 for r in ok_results if r.get("passed"))/len(ok_results) if ok_results else None,
            },
            "by_type": by_type, "results": results,
        }
    finally:
        gc.collect()
        try:
            td_obj.cleanup()
        except Exception:
            pass
    return out


class BudgetExceeded(Exception):
    pass

def cost_projection(e2e: dict) -> dict:
    m = e2e.get("metrics", {})
    avg_in = m.get("avg_input_tokens")
    avg_out = m.get("avg_output_tokens")
    proj = {
        "avg_input_tokens": avg_in,
        "avg_output_tokens": avg_out,
        "per_1000_questions": None,
        "price_estimate": None,
    }
    if avg_in is None or avg_out is None:
        return proj
    in_1k = avg_in * 1000
    out_1k = avg_out * 1000
    proj["per_1000_questions"] = {"input_tokens": round(in_1k), "output_tokens": round(out_1k), "total_tokens": round(in_1k + out_1k)}
    pin = os.getenv("PRICE_IN_PER_1M")
    pout = os.getenv("PRICE_OUT_PER_1M")
    if pin and pout:
        try:
            pinf = float(pin); poutf = float(pout)
            usd = (in_1k / 1_000_000) * pinf + (out_1k / 1_000_000) * poutf
            proj["price_estimate"] = {"usd_per_1000_questions": round(usd, 4), "price_in_per_1m": pinf, "price_out_per_1m": poutf, "currency_note": "USD unless env indicates otherwise; no hardcoded prices"}
        except Exception:
            pass
    return proj


def write_reports(report: dict, stamp: str) -> dict:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    base = REPORTS_DIR / stamp
    json_path = base.with_suffix(".json")
    md_path = base.with_suffix(".md")
    csv_path = base.with_suffix(".csv")
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [f"# Bench Report {stamp}", "", "## Key numbers"]
    for s in report.get("suites", []):
        name = s.get("suite")
        if s.get("error"):
            lines.append(f"- {name}: ERROR {s['error']}")
            continue
        if name == "ingest":
            m = s["metrics"]
            lines.append(f"- ingest: files={s['files']} chunks={s['chunks']} total_s={m['total_s']['median']:.3f} chunks/s={m['chunks_per_s']} idx_mb={m['index_mb']['median']:.2f} rss_mb={m['peak_rss_mb']['median']:.1f}")
        elif name == "retrieval":
            k4 = (s.get("per_k") or {}).get("4", {})
            lines.append(f"- retrieval k=4: p50={k4.get('p50_ms',0):.2f}ms p95={k4.get('p95_ms',0):.2f}ms p99={k4.get('p99_ms',0):.2f}ms qps={k4.get('queries_per_s',0):.2f}")
        elif name == "sweep":
            top = s.get("top5_k4", [])
            if top:
                t = top[0]
                lines.append(f"- sweep top k=4: hit@4={t['hit_at_k']:.3f} mrr={t['mrr']:.3f} model={t['embedding_model']} cs={t['chunk_size']} ov={t['chunk_overlap']}")
        elif name == "e2e":
            m = s.get("metrics", {})
            lines.append(f"- e2e: p50={m.get('total_p50_s')}s p95={m.get('total_p95_s')}s ttft_p95={m.get('ttft_p95_s')}s correctness={m.get('correctness')} calls={s.get('calls_used')}")
        elif name == "convert":
            lines.append(f"- convert: files={len(s.get('table', {}).get('rows', []))} cold={s.get('cold')}")
        elif name == "scale":
            lines.append(f"- scale: largest_pages={s.get('largest_completed_pages')} largest_mb={fmt_num(s.get('largest_completed_mb'), 2)} rss_drift_pct={fmt_num(s.get('rss_drift_pct'), 2)}")
        elif name == "contention":
            lines.append(f"- contention: seconds={s.get('seconds')} ready_never_false={s.get('ready_never_false')} peak_rss_mb={fmt_num(s.get('peak_rss_mb'), 1)}")
        elif name == "cost":
            lines.append(f"- cost: prices_set={s.get('prices_set')} qpd={s.get('questions_per_day')} daily_limit={s.get('daily_limit')}")
    if report.get("cost_projection"):
        cp = report["cost_projection"]
        p1k = cp.get("per_1000_questions") or {}
        lines.append(f"- cost/1kq: in={p1k.get('input_tokens')} out={p1k.get('output_tokens')} total={p1k.get('total_tokens')}" + (f" est_usd={cp['price_estimate']['usd_per_1000_questions']}" if cp.get('price_estimate') else ""))

    for s in report.get("suites", []):
        name = s.get("suite")
        lines += ["", f"## {name}"]
        if s.get("error"):
            lines.append(f"ERROR: {s['error']}")
            continue
        if name == "ingest":
            m = s["metrics"]
            lines.append("|metric|median|min|max|")
            lines.append("|---|---:|---:|---:|")
            for k in ["total_s","load_model_s","first_embed_s","load_s","split_s","embed_s","write_s","index_mb","peak_rss_mb"]:
                v=m[k]; lines.append(f"|{k}|{v['median']:.4f}|{v['min']:.4f}|{v['max']:.4f}|")
            lines.append(f"\nchunks/s={m['chunks_per_s']} embed_chunks/s={m['embed_chunks_per_s']} files={s['files']} chunks={s['chunks']}")
            if s.get("warnings"): lines.append("warnings: " + "; ".join(s["warnings"]))
        elif name == "retrieval":
            lines.append("|k|p50_ms|p95_ms|p99_ms|qps|embed_share|search_share|")
            lines.append("|---:|---:|---:|---:|---:|---:|---:|")
            for k,v in s["per_k"].items():
                lines.append(f"|{k}|{v['p50_ms']:.3f}|{v['p95_ms']:.3f}|{v['p99_ms']:.3f}|{v['queries_per_s']:.2f}|{v['embed_share']:.3f}|{v['search_share']:.3f}|")
        elif name == "sweep":
            lines.append("|rank|cur|model|cs|ov|k|hit@k|mrr|page_hit|gap|idx_mb|ingest_s|retr_ms|")
            lines.append("|---:|:--:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
            for r in s["rows"][:30]:
                cur = "*" if r.get("is_current") else ""
                lines.append(f"|{r.get('rank_k4','')}|{cur}|{r['embedding_model']}|{r['chunk_size']}|{r['chunk_overlap']}|{r['k']}|{(r['hit_at_k'] or 0):.3f}|{(r['mrr'] or 0):.3f}|{(r['page_hit'] or 0):.3f}|{(r['top1_score_gap'] or 0):.3f}|{r['index_mb']:.2f}|{r['ingest_s']:.2f}|{(r['avg_retrieval_ms'] or 0):.2f}|")
            if s.get("warnings"): lines.append("warnings: " + "; ".join(s["warnings"]))
        elif name == "e2e":
            m=s.get("metrics",{})
            lines.append("|metric|value|")
            lines.append("|---|---:|")
            for k in ["ttft_p50_s","ttft_p95_s","total_p50_s","total_p95_s","avg_input_tokens","avg_output_tokens","max_input_tokens","max_output_tokens","correctness"]:
                lines.append(f"|{k}|{m.get(k)}|")
            lines.append("\n|type|n|correctness|")
            lines.append("|---|---:|---:|")
            for t,v in s.get("by_type",{}).items():
                lines.append(f"|{t}|{v['n']}|{v['correctness']}")
            if s.get("rate_limit_events"): lines.append(f"rate_limit_events={len(s['rate_limit_events'])}")
            if s.get("aborted"): lines.append(f"aborted: {s.get('abort_reason')}")
    for s in report.get("suites", []):
        if s.get("table"):
            lines += md_table(s["suite"], s["table"])
    if report.get("recommendation"):
        lines += md_table("routing recommendation", report["recommendation"])
    if report.get("findings"):
        lines += ["", "## Findings", *[f"- {line}" for line in report["findings"]]]
    if report.get("counters"):
        lines += ["", "## Counters", "- " + ", ".join(f"{k}={v}" for k, v in report["counters"].items())]
    if report.get("regressions"):
        lines += ["", "## Regressions / Thresholds", *[f"- {r}" for r in report["regressions"]]]
    md_path.write_text("\n".join(lines), encoding="utf-8")

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["suite","metric","value","extra"])
        for s in report.get("suites", []):
            name=s.get("suite")
            if s.get("error"):
                w.writerow([name,"error",s["error"],""])
                continue
            if name=="ingest":
                for k,v in s["metrics"].items():
                    if isinstance(v,dict): w.writerow([name,k,v.get("median"),json.dumps(v)])
                    else: w.writerow([name,k,v,""])
            elif name=="retrieval":
                for k,v in s["per_k"].items():
                    for mk,mv in v.items(): w.writerow([name,f"k{k}.{mk}",mv,""])
            elif name=="sweep":
                for r in s["rows"]:
                    w.writerow([name,"row",r.get("hit_at_k"),json.dumps(r, ensure_ascii=False)])
            elif name=="e2e":
                for k,v in s.get("metrics",{}).items(): w.writerow([name,k,v,""])
            if s.get("table"):
                headers = s["table"]["headers"]
                for row in s["table"]["rows"]:
                    w.writerow([name, "row", "|".join(str(v) for v in row), json.dumps(dict(zip(headers, row)), ensure_ascii=False)])
        if report.get("recommendation"):
            for row in report["recommendation"]["rows"]:
                w.writerow(["recommendation", "row", "|".join(str(v) for v in row), ""])
    return {"json": str(json_path), "md": str(md_path), "csv": str(csv_path)}

def compare_baseline(report: dict, baseline: dict, cfg: dict) -> list[str]:
    issues = []
    th = cfg["thresholds"]
    # thresholds
    for s in report.get("suites", []):
        if s.get("error"):
            continue
        if s["suite"] == "retrieval":
            p95 = (s.get("per_k") or {}).get("4", {}).get("p95_ms")
            if p95 is not None and p95 > th["retrieval_p95_ms_k4_max"]:
                issues.append(f"FAIL retrieval_p95_ms_k4={p95:.2f} > {th['retrieval_p95_ms_k4_max']}")
        if s["suite"] == "sweep":
            hard_rows = [r for r in s.get("rows",[]) if r["k"]==4 and r.get("hit_at_k_hard") is not None]
            cur = [r for r in hard_rows if r.get("is_current")]
            if cur:
                h = cur[0]["hit_at_k_hard"]
                if h < th["hit_at_4_hard_min"]:
                    issues.append(f"FAIL hit_at_4_hard={h:.3f} < {th['hit_at_4_hard_min']}")
        if s["suite"] == "e2e":
            p95 = (s.get("metrics") or {}).get("total_p95_s")
            if p95 is not None and p95 > th["e2e_total_p95_s_max"]:
                issues.append(f"FAIL e2e_total_p95_s={p95:.3f} > {th['e2e_total_p95_s_max']}")
    # regression vs baseline
    b = baseline or {}
    for s in report.get("suites", []):
        if s.get("error"):
            continue
        if s["suite"] == "retrieval":
            cur = (s.get("per_k") or {}).get("4", {}).get("p95_ms")
            base = (((b.get("suites") or {}).get("retrieval") or {}).get("per_k") or {}).get("4", {}).get("p95_ms")
            if cur and base:
                if cur > base * (1 + th["latency_regression_pct_max"]/100):
                    issues.append(f"REGRESSION retrieval_p95_ms_k4 {cur:.2f} vs {base:.2f}")
        if s["suite"] == "sweep":
            cur_rows = [r for r in s.get("rows",[]) if r["k"]==4 and r.get("is_current")]
            base_rows = (((b.get("suites") or {}).get("sweep") or {}).get("rows") or [])
            base_cur = [r for r in base_rows if r.get("k")==4 and r.get("is_current")]
            if cur_rows and base_cur:
                cur_h = cur_rows[0].get("hit_at_k")
                base_h = base_cur[0].get("hit_at_k")
                if cur_h is not None and base_h is not None and (base_h - cur_h) > th["hit_at_4_regression_max"]:
                    issues.append(f"REGRESSION hit_at_4 {cur_h:.3f} vs {base_h:.3f}")
    return issues


def build_baseline(report: dict) -> dict:
    out = {"timestamp_utc": report.get("meta",{}).get("timestamp_utc"), "suites": {}}
    for s in report.get("suites", []):
        if s["suite"] == "retrieval":
            out["suites"]["retrieval"] = {"per_k": s.get("per_k")}
        elif s["suite"] == "sweep":
            out["suites"]["sweep"] = {"rows": [r for r in s.get("rows",[]) if r.get("k")==4]}
        elif s["suite"] == "e2e":
            out["suites"]["e2e"] = {"metrics": s.get("metrics")}
        elif s["suite"] == "ingest":
            out["suites"]["ingest"] = {"metrics": s.get("metrics")}
        elif s["suite"] == "convert":
            out["suites"]["convert"] = {"table": s.get("table")}
        elif s["suite"] == "scale":
            out["suites"]["scale"] = {"table": s.get("table"), "rss_drift_pct": s.get("rss_drift_pct")}
        elif s["suite"] == "contention":
            out["suites"]["contention"] = {"table": s.get("table"), "peak_rss_mb": s.get("peak_rss_mb")}
        elif s["suite"] == "cost":
            out["suites"]["cost"] = {"table": s.get("table"), "scenario": s.get("scenario")}
    return out

def make_table(headers, rows):
    return {"headers": list(headers), "rows": [list(row) for row in rows]}


def fmt_num(value, digits=3):
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def print_table(title: str, table: dict) -> None:
    headers = table["headers"]
    rows = [[fmt_num(cell) for cell in row] for row in table["rows"]]
    widths = [max(len(str(row[i])) for row in [headers, *rows]) for i in range(len(headers))]
    print(f"\n[{title}]")
    print("  ".join(str(h).ljust(widths[i]) for i, h in enumerate(headers)))
    print("  ".join("-" * width for width in widths))
    for row in rows:
        print("  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row)))


def md_table(title: str, table: dict) -> list[str]:
    headers = table["headers"]
    rows = [[fmt_num(cell) for cell in row] for row in table["rows"]]
    lines = ["", f"## {title}", "", "|" + "|".join(headers) + "|", "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        lines.append("|" + "|".join(str(cell) for cell in row) + "|")
    return lines


@contextmanager
def measure_peak():
    baseline = rss_mb()
    peak = {"baseline": baseline, "value": baseline}
    stop = threading.Event()

    def sample():
        while not stop.wait(0.01):
            peak["value"] = max(peak["value"], rss_mb())

    thread = threading.Thread(target=sample, name="bench-rss", daemon=True)
    thread.start()
    try:
        yield peak
    finally:
        stop.set()
        thread.join(timeout=1)
        peak["value"] = max(peak["value"], rss_mb())


def _call_with_metrics(fn):
    t0 = time.perf_counter()
    c0 = time.process_time()
    with measure_peak() as peak:
        result = fn()
    return result, time.perf_counter() - t0, time.process_time() - c0, max(0.0, peak["value"] - peak["baseline"])


def convert_once(path: Path, backend: str = "markitdown") -> tuple[list, dict]:
    from src import parser as parser_module

    for name in ("markitdown", "llamaparse"):
        try:
            parser_module.cache_path(path, name).unlink(missing_ok=True)
        except Exception:
            pass
    docs, wall, cpu, rss = _call_with_metrics(lambda: parser_module.convert(path, backend, allow_data_dir=True))
    text = "\n".join(doc.page_content for doc in docs)
    return docs, {
        "wall_s": wall,
        "cpu_s": cpu,
        "rss_delta_mb": rss,
        "chars": len(text),
        "table_rows": sum(1 for line in text.splitlines() if line.lstrip().startswith("|")),
        "pages": len(docs),
        "text": text,
    }


def cold_convert(path: Path) -> dict:
    from src import parser as parser_module

    parser_module._converter.cache_clear()
    try:
        parser_module.cache_path(path, "markitdown").unlink(missing_ok=True)
    except Exception:
        pass
    for name in [name for name in sys.modules if name == "markitdown" or name.startswith("markitdown.")]:
        sys.modules.pop(name, None)
    docs, wall, cpu, rss = _call_with_metrics(lambda: parser_module.convert(path, "markitdown", allow_data_dir=True))
    return {"wall_s": wall, "cpu_s": cpu, "rss_delta_mb": rss, "chars": sum(len(doc.page_content) for doc in docs)}


def install_guards(args) -> None:
    from src import chain as chain_module
    from src import config as config_module
    from src import parser as parser_module

    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    NETWORK_STATE["measure_llama"] = bool(args.measure_llamaparse)
    original_connect = socket.socket.connect
    original_create = socket.create_connection

    def is_local(address):
        host = address[0] if isinstance(address, tuple) and address else address
        host = str(host).lower()
        return host in ("localhost", "127.0.0.1", "::1", "") or host.startswith("127.")

    def blocked_connect(self, address):
        if NETWORK_STATE["allowed"] or is_local(address):
            return original_connect(self, address)
        NETWORK_STATE["blocks"] += 1
        raise RuntimeError("network access disabled in benchmark")

    def blocked_create(address, *a, **kw):
        if NETWORK_STATE["allowed"] or is_local(address):
            return original_create(address, *a, **kw)
        NETWORK_STATE["blocks"] += 1
        raise RuntimeError("network access disabled in benchmark")

    socket.socket.connect = blocked_connect
    socket.create_connection = blocked_create

    def no_cohere(*a, **kw):
        CALL_COUNTERS["cohere"] += 1
        raise RuntimeError("Cohere calls are disabled in benchmark")

    for module in (config_module, chain_module):
        if hasattr(module, "get_llm"):
            setattr(module, "get_llm", no_cohere)

    real_llama = parser_module._llama_pages

    def guarded_llama(path):
        from src.upload import page_count

        if not NETWORK_STATE["measure_llama"]:
            raise RuntimeError("LlamaParse network calls are disabled in benchmark")
        pages = page_count(path, path.suffix.lower())
        if CALL_COUNTERS["llamaparse_pages"] + pages > 6:
            raise RuntimeError("LlamaParse page budget (6) exhausted")
        CALL_COUNTERS["llamaparse"] += 1
        CALL_COUNTERS["llamaparse_pages"] += pages
        old = NETWORK_STATE["allowed"]
        NETWORK_STATE["allowed"] = True
        try:
            return real_llama(path)
        finally:
            NETWORK_STATE["allowed"] = old

    parser_module._llama_pages = guarded_llama


@contextmanager
def temp_app_paths(root: Path, parser_mode: str = "markitdown"):
    from src import chain as chain_module
    from src import config as config_module
    from src import db as db_module
    from src import ingest as ingest_module
    from src import parser as parser_module
    from src import upload as upload_module

    root.mkdir(parents=True, exist_ok=True)
    subs = {
        "data": root / "data",
        "uploads": root / "uploads",
        "storage": root / "storage",
        "markdown": root / "markdown",
        "cache": root / "cache",
        "persist": root / "persist",
    }
    for path in subs.values():
        path.mkdir(parents=True, exist_ok=True)
    targets = [
        (config_module, "DATA_DIR", subs["data"]),
        (config_module, "PERSIST_DIR", subs["persist"]),
        (config_module, "STORAGE_DIR", subs["storage"]),
        (config_module, "DB_PATH", subs["storage"] / "app.db"),
        (config_module, "UPLOAD_DIR", subs["uploads"]),
        (config_module, "MARKDOWN_DIR", subs["markdown"]),
        (config_module, "PARSER_MODE", parser_mode),
        (config_module, "LLAMA_CLOUD_API_KEY", "" if parser_mode != "llamaparse" else "bench-key"),
        (chain_module, "PERSIST_DIR", subs["persist"]),
        (chain_module, "COLLECTION_NAME", f"bench_{parser_mode}"),
        (ingest_module, "DATA_DIR", subs["data"]),
        (ingest_module, "PERSIST_DIR", subs["persist"]),
        (ingest_module, "COLLECTION_NAME", f"bench_{parser_mode}"),
        (parser_module, "CACHE_DIR", subs["cache"]),
        (parser_module, "LLAMA_CLOUD_API_KEY", "" if parser_mode != "llamaparse" else "bench-key"),
        (eval_run_module(), "DATA_DIR", subs["data"]),
    ]
    saved = {}
    db_module.reset_connections()
    for module, name, value in targets:
        saved[(module, name)] = getattr(module, name)
        setattr(module, name, value)
    try:
        yield subs
    finally:
        for (module, name), value in reversed(saved.items()):
            setattr(module, name, value)
        db_module.reset_connections()
        if hasattr(upload_module.get_executor, "clear"):
            upload_module.get_executor.clear()


def eval_run_module():
    from eval import run_eval as module

    return module


def fixture_paths(root: Path) -> dict:
    from docx import Document as DocxDocument
    from openpyxl import Workbook
    from pptx import Presentation
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    root.mkdir(parents=True, exist_ok=True)

    def pdf(name: str, pages: int) -> Path:
        path = root / name
        doc = canvas.Canvas(str(path), pagesize=letter)
        for page in range(1, pages + 1):
            doc.drawString(72, 720, f"Page {page} revenue 468.9")
            doc.drawString(72, 700, "| Region | Revenue |")
            doc.drawString(72, 685, "| --- | --- |")
            doc.drawString(72, 670, f"| DACH | {page} |")
            doc.showPage()
        doc.save()
        return path

    out = {"pdf_10": pdf("fixture_pdf_10.pdf", 10), "pdf_50": pdf("fixture_pdf_50.pdf", 50), "pdf_200": pdf("fixture_pdf_200.pdf", 200)}

    doc = DocxDocument()
    for page in range(100):
        doc.add_heading(f"Section {page + 1}", level=1)
        doc.add_paragraph("Operational text for this page. " * 12)
        if page < 99:
            doc.add_page_break()
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "Metric"
        table.cell(0, 1).text = "Value"
        table.cell(1, 0).text = "Revenue"
        table.cell(1, 1).text = "468.9"
    out["docx_100"] = root / "fixture_docx_100.docx"
    doc.save(str(out["docx_100"]))

    prs = Presentation()
    for slide in range(60):
        shape = prs.slides.add_slide(prs.slide_layouts[1])
        shape.shapes.title.text = f"Slide {slide + 1}"
        shape.placeholders[1].text = "Electric trucks 142"
    out["pptx_60"] = root / "fixture_pptx_60.pptx"
    prs.save(str(out["pptx_60"]))

    book = Workbook()
    book.remove(book.active)
    for sheet_no in range(5):
        sheet = book.create_sheet(f"Sheet{sheet_no + 1}")
        sheet.append(["Region", "Revenue"])
        for row in range(10_000):
            sheet.append([f"Region{row}", row])
    out["xlsx_50k"] = root / "fixture_xlsx_50k.xlsx"
    book.save(str(out["xlsx_50k"]))

    small = Workbook()
    sheet = small.active
    sheet.title = "Summary"
    sheet.append(["Region", "Revenue"])
    for row in range(100):
        sheet.append([f"Region{row}", row])
    out["xlsx_small"] = root / "fixture_xlsx_small.xlsx"
    small.save(str(out["xlsx_small"]))

    out["html"] = root / "fixture.html"
    out["html"].write_text("<html><body><table><tr><td>Region</td><td>DACH</td></tr></table></body></html>", encoding="utf-8")
    out["csv"] = root / "fixture.csv"
    out["csv"].write_text("Region,Revenue\nDACH,3045\nBenelux,55.9\n", encoding="utf-8")
    return out


def load_measurements() -> dict:
    if not MEASUREMENTS_PATH.exists():
        return {}
    try:
        return json.loads(MEASUREMENTS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_measurements(payload: dict) -> None:
    current = load_measurements()
    current.update(payload)
    MEASUREMENTS_PATH.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")


def stage_corpus(root: Path, fixtures: dict) -> dict[str, Path]:
    data = root / "data"
    data.mkdir(parents=True, exist_ok=True)
    files = {}
    exts = {".pdf", ".docx", ".pptx", ".xlsx", ".html", ".csv"}
    for path in sorted(DATA_DIR.rglob("*")):
        if path.is_file() and path.suffix.lower() in exts and not path.name.startswith("TEST_"):
            files[path.name] = path
    for key, path in fixtures.items():
        files[path.name] = path
    staged = {}
    for name, source in files.items():
        target = data / name
        if source != target:
            shutil.copy2(source, target)
        staged[name] = target
    return staged


def _cached_llama(path: Path) -> tuple[str, str] | None:
    digest = hashlib.sha1(path.read_bytes()).hexdigest()
    for name in (f"{digest}.llamaparse.json", f"{digest}.json"):
        cache = PARSE_CACHE_DIR / name
        if cache.is_file():
            payload = json.loads(cache.read_text(encoding="utf-8"))
            text = "\n".join(page.get("markdown", "") for page in payload.get("pages", []))
            return text, "n/a (cached)"
    return None


def _expected(text: str) -> str:
    found = [value for value in EXPECTED_STRINGS if value in text]
    return ",".join(found) or "-"


def suite_convert(runs: int, fixtures: dict, measure_llama: bool) -> dict:
    from src import parser as parser_module

    rows = []
    measurements = {}
    with tempfile.TemporaryDirectory(prefix="bench_convert_", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        with temp_app_paths(root):
            staged = stage_corpus(root, fixtures)
            first = next(iter(staged.values()))
            cold = cold_convert(first)
            rows.append([
                first.name, "markitdown-cold", "1", fmt_num(cold["wall_s"]), "-",
                fmt_num(cold["cpu_s"]), fmt_num(cold["rss_delta_mb"]), cold["chars"], "-", "first call incl import",
            ])
            for name, path in staged.items():
                samples, errors = [], []
                for _ in range(max(1, runs)):
                    try:
                        _, metrics = convert_once(path)
                        samples.append(metrics)
                    except Exception as exc:
                        errors.append(str(exc).splitlines()[0][:80])
                if not samples:
                    rows.append([name, "markitdown", "0", "failed", "-", "-", "-", "-", "-", errors[0] if errors else "failed"])
                    continue
                walls = [s["wall_s"] for s in samples]
                cpus = [s["cpu_s"] for s in samples]
                rss = [s["rss_delta_mb"] for s in samples]
                med = samples[len(samples) // 2]
                rows.append([
                    name, "markitdown", med["pages"], fmt_num(statistics.median(walls)),
                    f"{min(walls):.3f}-{max(walls):.3f}", fmt_num(statistics.median(cpus)),
                    fmt_num(statistics.median(rss)), med["chars"], med["table_rows"], _expected(med["text"]),
                ])
                measurements[name] = {
                    "ext": path.suffix.lower(), "pages": med["pages"], "chars": med["chars"],
                    "wall_s": statistics.median(walls), "cpu_s": statistics.median(cpus),
                    "rss_delta_mb": statistics.median(rss), "table_rows": med["table_rows"],
                }
                if path.suffix.lower() == ".pdf":
                    cached = _cached_llama(path)
                    if cached:
                        text, latency = cached
                        rows.append([name, "llamaparse", "-", latency, "-", "-", "-", len(text), sum(1 for line in text.splitlines() if line.lstrip().startswith("|")), _expected(text)])
                    elif measure_llama:
                        try:
                            docs = parser_module.convert(path, "llamaparse", allow_data_dir=True, source=name)
                            text = "\n".join(doc.page_content for doc in docs)
                            rows.append([name, "llamaparse", len(docs), "measured", "-", "-", "-", len(text), sum(1 for line in text.splitlines() if line.lstrip().startswith("|")), _expected(text)])
                        except Exception as exc:
                            rows.append([name, "llamaparse", "-", "failed", "-", "-", "-", "-", "-", str(exc)[:80]])
    save_measurements({"convert": measurements})
    return {
        "suite": "convert",
        "runs": runs,
        "cold": "first call after import; modules evicted before timing",
        "table": make_table(
            ["file", "backend", "pages", "wall_med_s", "wall_minmax_s", "cpu_med_s", "rss_delta_mb", "chars", "table_rows", "expected_strings"],
            rows,
        ),
        "warnings": [],
    }


def _ingest_one(path: Path, root: Path) -> dict:
    from src import chain as chain_module
    from src import db as db_module
    from src import ingest as ingest_module
    from src import upload as upload_module
    from src.config import get_embeddings

    store = Chroma(
        collection_name=f"bench_scale_{path.stem}",
        persist_directory=str(root / "persist" / path.stem),
        embedding_function=get_embeddings(),
        collection_metadata={"embed_model": EMBED_MODEL},
    )
    original = chain_module.get_vectorstore
    chain_module.get_vectorstore = lambda: store
    try:
        meta = upload_module.validate_upload(path.name, path.read_bytes())
        upload_module.save_upload(meta, path.read_bytes())
        row, _ = db_module.create_document(
            meta["filename"], meta["sha256"], meta["ext"], meta["size_bytes"], "markitdown"
        )
        before = dir_size_mb(root / "persist" / path.stem)
        t0 = time.perf_counter()
        c0 = time.process_time()
        with measure_peak() as peak:
            result = ingest_module.ingest_document(row["id"])
        wall = time.perf_counter() - t0
        cpu = time.process_time() - c0
        growth = dir_size_mb(root / "persist" / path.stem) - before
        return {
            "wall_s": wall,
            "cpu_s": cpu,
            "rss_delta_mb": max(0.0, peak["value"] - peak["baseline"]),
            "chunks": result["chunks"],
            "index_growth_mb": growth,
            "status": "ready",
        }
    except Exception as exc:
        return {"wall_s": None, "cpu_s": None, "rss_delta_mb": None, "chunks": 0, "index_growth_mb": 0.0, "status": f"failed: {str(exc).splitlines()[0][:70]}"}
    finally:
        chain_module.get_vectorstore = original
        _release_chroma(store)


def _page_split_experiment(source: Path, root: Path) -> tuple[dict, dict]:
    from pypdf import PdfReader, PdfWriter
    from src import ingest as ingest_module
    from src.config import get_embeddings

    if not source.is_file():
        raise RuntimeError(f"page experiment source missing: {source}")
    local_source = root / "data" / source.name
    if source.resolve() != local_source.resolve():
        shutil.copy2(source, local_source)
    source = local_source
    reader = PdfReader(str(source))
    split_dir = root / "data" / "page_split"
    split_dir.mkdir(parents=True, exist_ok=True)
    docs = []
    t0 = time.perf_counter()
    for number, page in enumerate(reader.pages, 1):
        target = split_dir / f"page_{number}.pdf"
        writer = PdfWriter()
        writer.add_page(page)
        with target.open("wb") as handle:
            writer.write(handle)
        _, metrics = convert_once(target)
        text = metrics.get("text", "")
        if text:
            docs.append(Document(page_content=text, metadata={"source": source.name, "page": number}))
    overhead = time.perf_counter() - t0
    whole_docs, whole_metrics = convert_once(source)
    for doc in whole_docs:
        doc.metadata["page"] = None
    embeddings = get_embeddings()
    embeddings.embed_query("warmup")
    cases = [case for case in load_dataset(ROOT / "eval" / "dataset_hard.jsonl") if "h27" <= case["id"] <= "h38"]
    hits = {"whole": 0, "split": 0}
    for label, corpus in (("whole", whole_docs), ("split", docs)):
        chunks = ingest_module._split(corpus, True)
        if not chunks:
            continue
        store = Chroma(
            collection_name=f"bench_pages_{label}",
            persist_directory=str(root / "persist" / f"pages_{label}"),
            embedding_function=embeddings,
            collection_metadata={"embed_model": EMBED_MODEL},
        )
        store._collection.add(
            ids=[hashlib.sha1(f"{label}{i}{c.page_content}".encode()).hexdigest() for i, c in enumerate(chunks)],
            embeddings=embeddings.embed_documents([c.page_content for c in chunks]),
            documents=[c.page_content for c in chunks],
            metadatas=[{k: v for k, v in c.metadata.items() if v is not None} for c in chunks],
        )
        for case in cases:
            retrieved, _, _ = query_with_timing(store, embeddings, case["question"], 4)
            if any(relevant_chunk(chunk, case) for chunk in retrieved):
                hits[label] += 1
        _release_chroma(store)
        store = None
    n = len(cases) or 1
    return (
        {"whole_page_hit": hits["whole"] / n, "split_page_hit": hits["split"] / n, "split_s": overhead, "whole_s": whole_metrics["wall_s"]},
        {"cases": n, "split_pages": len(docs), "overhead_x": overhead / whole_metrics["wall_s"] if whole_metrics["wall_s"] else None},
    )


def suite_scale(runs: int, fixtures: dict, measure_pages: bool) -> dict:
    rows = []
    measurements = {}
    timeouts = []
    completed = []
    drift = None
    with tempfile.TemporaryDirectory(prefix="bench_scale_", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        with temp_app_paths(root):
            staged = stage_corpus(root, fixtures)
            targets = {key: staged[path.name] for key, path in fixtures.items() if key != "html" and key != "csv"}
            for key, path in targets.items():
                payload = path.read_bytes()
                pages = upload_module_page_count(payload, path.suffix.lower())
                size_mb = len(payload) / (1024 * 1024)
                try:
                    _, metrics = convert_once(path)
                    chunks = ingest_module_split(path, metrics["text"])
                    embed_seconds = embedding_seconds(chunks, root, key)
                    ing = _ingest_one(path, root)
                    rows.append([
                        key, pages, fmt_num(size_mb), fmt_num(metrics["wall_s"]),
                        fmt_num(metrics["wall_s"] / pages) if pages else "-",
                        fmt_num(metrics["rss_delta_mb"]), metrics["chars"], len(chunks),
                        fmt_num(embed_seconds), fmt_num(ing["wall_s"]), fmt_num(ing["index_growth_mb"]),
                        fmt_num(metrics["wall_s"] / size_mb) if size_mb else "-", ing["status"],
                    ])
                    measurements[key] = {"ext": path.suffix.lower(), "pages": pages, "chars": metrics["chars"], "wall_s": metrics["wall_s"], "cpu_s": metrics["cpu_s"], "rss_delta_mb": metrics["rss_delta_mb"], "chunks": len(chunks), "embed_s": embed_seconds, "ingest_s": ing["wall_s"]}
                    if ing["status"] == "ready":
                        completed.append((pages, size_mb))
                except Exception as exc:
                    message = str(exc).splitlines()[0][:80]
                    timeouts.append(f"{key}: {message}\n{traceback.format_exc(limit=4)}")
                    rows.append([key, pages, fmt_num(size_mb), "failed", "-", "-", "-", "-", "-", "-", "-", "-", message])

            pdf50 = targets["pdf_50"]
            rss_samples = []
            for _ in range(20):
                convert_once(pdf50)
                rss_samples.append(rss_mb())
            drift = (max(rss_samples) - min(rss_samples)) / rss_samples[0] * 100 if rss_samples and rss_samples[0] else None
            rows.append(["rss_drift_20", 50, "-", "-", "-", fmt_num(drift), "-", "-", "-", "-", "-", "-", "percent"])

            if measure_pages:
                report, extra = _page_split_experiment(TEST_DATA_DIR / "vantara_annual_report_2025.pdf", root)
                rows.append(["page_experiment_whole", 4, "-", fmt_num(report["whole_s"]), "-", "-", "-", "-", "-", "-", "-", "-", f"page_hit={fmt_num(report['whole_page_hit'])}"])
                rows.append(["page_experiment_split", extra["split_pages"], "-", fmt_num(report["split_s"]), "-", "-", "-", "-", "-", "-", "-", "-", f"page_hit={fmt_num(report['split_page_hit'])} overhead_x={fmt_num(extra['overhead_x'])}"])
    save_measurements({"scale": measurements})
    largest = max(completed) if completed else (0, 0)
    return {
        "suite": "scale",
        "runs": runs,
        "table": make_table(
            ["fixture", "pages", "size_mb", "convert_s", "s_per_page", "rss_delta_mb", "chars", "chunks", "embed_s", "ingest_s", "index_growth_mb", "mb_per_s", "status"],
            rows,
        ),
        "rss_drift_pct": drift,
        "largest_completed_pages": largest[0],
        "largest_completed_mb": largest[1],
        "failed_files": timeouts,
        "warnings": [],
    }


def upload_module_page_count(payload: bytes, ext: str) -> int:
    from src.upload import page_count_bytes

    return page_count_bytes(payload, ext)


def ingest_module_split(path: Path, text: str) -> list:
    from src.ingest import _split

    return _split([Document(page_content=text, metadata={"source": path.name})], True)


def embedding_seconds(chunks: list, root: Path, key: str) -> float:
    from src.config import get_embeddings

    if not chunks:
        return 0.0
    embeddings = get_embeddings()
    target = root / "embeddings" / key
    target.mkdir(parents=True, exist_ok=True)
    embeddings.embed_query("warmup")
    t0 = time.perf_counter()
    embeddings.embed_documents([chunk.page_content for chunk in chunks])
    return time.perf_counter() - t0


def _latency_stats(values: list[float]) -> dict:
    return {
        "p50": pct(values, 50),
        "p95": pct(values, 95),
        "p99": pct(values, 99),
        "n": len(values),
    }


def _create_upload(root: Path, source: Path, suffix: str = "") -> str:
    from src import db as db_module
    from src import upload as upload_module

    payload = source.read_bytes()
    if suffix:
        payload += f"\n<!-- {suffix} -->".encode()
    meta = upload_module.validate_upload(f"{source.stem}{suffix}{source.suffix}", payload)
    upload_module.save_upload(meta, payload)
    row, _ = db_module.create_document(meta["filename"], meta["sha256"], meta["ext"], meta["size_bytes"], "markitdown")
    return row["id"]


def _contention_phase(client, store, embeddings, questions, seconds, futures, label, api_rows, ready_flags):
    from backend import state as state_module

    samples = []
    stop = threading.Event()
    active = threading.Event()
    active.set()
    auth_resp = client.post(
        "/auth/register",
        json={
            "email": "bench@example.com",
            "password": "bench-password",
            "invite_code": os.environ.get("INVITE_CODE", "bench-invite"),
        },
    )
    if auth_resp.status_code == 409:
        auth_resp = client.post(
            "/auth/login",
            json={"email": "bench@example.com", "password": "bench-password"},
        )
    token = auth_resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    def watcher():
        for future in futures:
            try:
                future.result(timeout=seconds + 30)
            except Exception:
                pass
        active.clear()

    watcher_thread = threading.Thread(target=watcher, name="bench-jobs", daemon=True)
    if futures:
        watcher_thread.start()
    else:
        active.clear()

    def run():
        tick = time.monotonic()
        end = tick + seconds
        index = 0
        while time.monotonic() < end and not stop.is_set():
            t0 = time.perf_counter()
            query_with_timing(store, embeddings, questions[index % len(questions)], 4)
            samples.append((time.perf_counter() - t0) * 1000)
            CONTENTION_PEAK["mb"] = max(CONTENTION_PEAK["mb"], rss_mb())
            for route in ("/health", "/documents"):
                t1 = time.perf_counter()
                response = client.get(route, headers=headers)
                api_rows.append((label, route, (time.perf_counter() - t1) * 1000, response.status_code))
            ready_flags.append((label, state_module.ready()))
            index += 1
            tick += 1.0
            time.sleep(max(0.0, tick - time.monotonic()))

    thread = threading.Thread(target=run, name=f"bench-client-{label}", daemon=True)
    thread.start()
    thread.join(timeout=seconds + 5)
    stop.set()
    return samples


def _single_core() -> list[int] | None:
    try:
        process = psutil.Process(os.getpid())
        original = list(process.cpu_affinity())
        process.cpu_affinity([original[0]])
        return original
    except Exception:
        return None


def _queue_probe(root: Path, fixtures: dict, executor) -> dict:
    from src import upload as upload_module

    original = upload_module._run
    starts, ends = {}, {}

    def timed(doc_id):
        starts[doc_id] = time.monotonic()
        try:
            return original(doc_id)
        finally:
            ends[doc_id] = time.monotonic()

    upload_module._run = timed
    submitted = {}
    try:
        for index in range(5):
            doc_id = _create_upload(root, fixtures["html"], suffix=f"-{index}")
            submitted[doc_id] = time.monotonic()
            upload_module.submit(doc_id)
        while len(ends) < 5:
            time.sleep(0.05)
        waits = [starts[doc_id] - submitted[doc_id] for doc_id in submitted]
        return {"waits_s": waits, "total_s": max(ends.values()) - min(submitted.values())}
    finally:
        upload_module._run = original


def suite_contention(seconds: int, fixtures: dict) -> dict:
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    os.environ["INVITE_CODE"] = "bench-invite"
    os.environ["TOKEN_SECRET"] = "bench-secret"
    os.environ["DISABLE_WARMUP"] = "1"

    from backend import api as api_module
    from backend import state as state_module
    from fastapi.testclient import TestClient
    from src import chain as chain_module
    from src import config as config_module
    from src import upload as upload_module

    rows = []
    api_rows = []
    ready_flags = []
    queue = {}
    CONTENTION_PEAK["mb"] = rss_mb()
    with tempfile.TemporaryDirectory(prefix="bench_contention_", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        with temp_app_paths(root):
            staged = stage_corpus(root, fixtures)
            files = [path for name, path in staged.items() if name.endswith((".md", ".txt", ".pdf"))]
            warnings = []
            idx = build_index(root / "persist", files, EMBED_MODEL, CHUNK_SIZE, CHUNK_OVERLAP, warnings)
            store, embeddings = idx["store"], idx["embeddings"]
            runtime = SimpleNamespace(store=store, answer_chain=None, timings_ms={})
            saved = {
                "get_vectorstore": chain_module.get_vectorstore,
                "get_executor": upload_module.get_executor,
                "warmup_runtime": state_module._warmup_runtime,
                "warmup_error": state_module._warmup_error,
                "wait": state_module.wait_for_runtime,
            }
            chain_module.get_vectorstore = lambda: store
            api_module.app.dependency_overrides[api_module.runtime_dep] = lambda: runtime
            state_module._warmup_runtime = runtime
            state_module._warmup_error = None
            state_module._warmup_event.set()
            state_module.wait_for_runtime = lambda timeout=None: runtime
            executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bench-rag-ingest")
            upload_module.get_executor = lambda: executor
            questions = [case["question"] for case in retrieval_cases(DEFAULT_DATASETS)][:60] or ["What was the net income in 2025?"]
            with TestClient(api_module.app) as client:
                idle = _contention_phase(client, store, embeddings, questions, max(5, seconds // 6), [], "idle", api_rows, ready_flags)
                idle_stats = _latency_stats(idle)
                for label, limit_core in (("multi_core", False), ("single_core", True)):
                    original = _single_core() if limit_core else None
                    if limit_core and original is None:
                        rows.append(["single_core", "-", "-", "-", "-", "not available", "cpu_affinity unsupported"])
                        continue
                    jobs = []
                    for key in ("pdf_50", "xlsx_small"):
                        doc_id = _create_upload(root, staged[fixtures[key].name])
                        jobs.append(upload_module.submit(doc_id))
                    during = _contention_phase(client, store, embeddings, questions, seconds, jobs, "single_core" if original else "multi_core", api_rows, ready_flags)
                    for future in jobs:
                        future.result(timeout=seconds + 30)
                    stats = _latency_stats(during)
                    ratio = stats["p95"] / idle_stats["p95"] if idle_stats["p95"] else None
                    rows.append([label, fmt_num(idle_stats["p50"]), fmt_num(stats["p50"]), fmt_num(idle_stats["p95"]), fmt_num(stats["p95"]), fmt_num(ratio), fmt_num(stats["p99"]), str(all(flag for phase, flag in ready_flags if phase == label))])
                    for route in ("/health", "/documents"):
                        i_values = [value for phase, name, value, status in api_rows if phase == "idle" and name == route]
                        d_values = [value for phase, name, value, status in api_rows if phase == label and name == route]
                        i_stat = _latency_stats(i_values)
                        d_stat = _latency_stats(d_values)
                        d_ratio = d_stat["p95"] / i_stat["p95"] if i_stat["p95"] else None
                        rows.append([f"{label}:{route}", fmt_num(i_stat["p50"]), fmt_num(d_stat["p50"]), fmt_num(i_stat["p95"]), fmt_num(d_stat["p95"]), fmt_num(d_ratio), fmt_num(d_stat["p99"]), "auth" if route == "/documents" else "public"])
                    if original:
                        psutil.Process(os.getpid()).cpu_affinity(original)
                queue = _queue_probe(root, fixtures, executor)
                rows.append(["queue_5", "-", "-", "-", "-", fmt_num(queue["total_s"]), ",".join(fmt_num(value, 2) for value in queue["waits_s"]), "single worker"])
            api_module.app.dependency_overrides.clear()
            chain_module.get_vectorstore = saved["get_vectorstore"]
            upload_module.get_executor = saved["get_executor"]
            state_module._warmup_runtime = saved["warmup_runtime"]
            state_module._warmup_error = saved["warmup_error"]
            state_module.wait_for_runtime = saved["wait"]
            executor.shutdown(wait=True, cancel_futures=True)
            _release_chroma(store)
    all_ready = all(flag for _, flag in ready_flags)
    return {
        "suite": "contention",
        "seconds": seconds,
        "table": make_table(
            ["phase", "idle_p50_ms", "during_p50_ms", "idle_p95_ms", "during_p95_ms", "ratio_or_total", "p99_or_waits", "note"],
            rows,
        ),
        "ready_never_false": all_ready,
        "peak_rss_mb": CONTENTION_PEAK["mb"],
        "queue": queue,
        "warnings": [],
    }


def _package_size_mb(name: str) -> float:
    try:
        from importlib.metadata import distribution

        total = 0
        for item in distribution(name).files or []:
            path = Path(item.locate()) if hasattr(item, "locate") else None
            if path and path.is_file():
                total += path.stat().st_size
        return total / (1024 * 1024)
    except Exception:
        return 0.0


def _installed_size_mb() -> float:
    total = 0.0
    for base in site.getsitepackages():
        path = Path(base)
        if path.is_dir():
            for child in path.rglob("*"):
                if child.is_file():
                    try:
                        total += child.stat().st_size
                    except OSError:
                        pass
    return total / (1024 * 1024)


def _docker_size_mb() -> tuple[float | None, str]:
    if not shutil.which("docker"):
        return None, "docker unavailable"
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", "rag-chatbot", "--format", "{{.Size}}"],
            capture_output=True, text=True, check=False, timeout=20,
        )
        if result.returncode == 0 and result.stdout.strip().isdigit():
            return int(result.stdout.strip()) / (1024 * 1024), "docker image rag-chatbot"
        return None, "docker available; image not built"
    except Exception as exc:
        return None, f"docker unavailable: {str(exc)[:60]}"


def _stored_chat_chars() -> tuple[int, int, str]:
    chars_in = chars_out = 0
    found = False
    for path in sorted(REPORTS_DIR.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        for suite in payload.get("suites", []):
            if suite.get("suite") != "e2e":
                continue
            for row in suite.get("results", []):
                if "input_chars" in row:
                    chars_in += int(row.get("input_chars") or 0)
                    chars_out += int(row.get("output_chars") or 0)
                    found = True
                elif row.get("input_tokens"):
                    chars_in += int(row["input_tokens"]) * 4
                    chars_out += int(row.get("output_tokens") or 0) * 4
                    found = True
    if not found:
        for path in sorted((ROOT / "eval" / "reports").glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            answer = payload.get("answer") or {}
            if answer.get("tokens_in") or answer.get("tokens_out"):
                chars_in += int(answer.get("tokens_in") or 0) * 4
                chars_out += int(answer.get("tokens_out") or 0) * 4
                found = True
    note = "usage_metadata unavailable; chars estimated as stored tokens*4" if not found else "stored chars/tokens; chars/4 token estimate"
    return chars_in, chars_out, note


def _measure_fallback(fixtures: dict) -> dict:
    from src.config import get_embeddings

    out = {}
    with tempfile.TemporaryDirectory(prefix="bench_cost_", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        with temp_app_paths(root):
            staged = stage_corpus(root, fixtures)
            embeddings = get_embeddings()
            embeddings.embed_query("warmup")
            for key in ("pdf_10", "docx_100", "pptx_60", "xlsx_50k"):
                path = staged[fixtures[key].name]
                try:
                    _, metrics = convert_once(path)
                    chunks = ingest_module_split(path, metrics["text"])
                    embed_s = embedding_seconds(chunks, root, key)
                    out[path.suffix.lower()] = {
                        "pages": metrics["pages"] or 1,
                        "cpu_s": metrics["cpu_s"],
                        "chars": metrics["chars"],
                        "rss_delta_mb": metrics["rss_delta_mb"],
                        "embed_s": embed_s,
                        "chunks": len(chunks),
                    }
                except Exception:
                    continue
    return out


def suite_cost(cfg: dict) -> dict:
    from src import config as config_module
    from src.config import get_embeddings

    cost_cfg = cfg["cost"]
    scenario = cost_cfg["scenario"]
    total_docs = int(scenario["docs"])
    types = scenario["types"]
    ext_pages = {".pdf": 0.0, ".docx": 0.0, ".pptx": 0.0, ".xlsx": 0.0}
    all_pages = auto_pages = 0.0
    original_mode = config_module.PARSER_MODE
    config_module.PARSER_MODE = "auto"
    try:
        for raw_ext, spec in types.items():
            ext = raw_ext if raw_ext.startswith(".") else f".{raw_ext}"
            pages = total_docs * float(spec["share"]) * float(spec["avg_pages"])
            ext_pages[ext] += pages
            all_pages += pages
            if config_module.choose_backend(ext, int(spec["avg_pages"]), api_key="bench-key") == "llamaparse":
                auto_pages += pages
    finally:
        config_module.PARSER_MODE = original_mode

    measurements = load_measurements()
    rates = measurements.get("scale") or {key: value for key, value in (measurements.get("convert") or {}).items() if value.get("pages")}
    if not rates:
        with tempfile.TemporaryDirectory(prefix="bench_cost_fixtures_") as fixture_tmp:
            rates = _measure_fallback(fixture_paths(Path(fixture_tmp)))
    by_ext = {}
    for value in rates.values():
        ext = value.get("ext") or Path(value.get("fixture", "x.pdf")).suffix.lower()
        if ext in ext_pages:
            by_ext.setdefault(ext, []).append(value)
    cpu_total = 0.0
    embed_total = 0.0
    peak_delta = 0.0
    for ext, pages in ext_pages.items():
        rows = by_ext.get(ext) or []
        if not rows:
            continue
        cpu_per_page = statistics.median([row["cpu_s"] / max(1, row["pages"]) for row in rows])
        chunks_per_page = statistics.median([row.get("chunks", max(1, row["chars"] // CHUNK_SIZE)) / max(1, row["pages"]) for row in rows])
        embed_per_chunk = statistics.median([row["embed_s"] / max(1, row.get("chunks", 1)) for row in rows]) if any(row.get("embed_s") for row in rows) else 0.0
        cpu_total += pages * cpu_per_page
        embed_total += pages * chunks_per_page * embed_per_chunk
        peak_delta = max(peak_delta, max(row.get("rss_delta_mb") or 0 for row in rows))

    chars_in, chars_out, char_note = _stored_chat_chars()
    tokens_in = chars_in / 4
    tokens_out = chars_out / 4
    questions = int(cost_cfg["questions_per_day"])
    daily_limit = int(os.getenv("LLM_CALL_LIMIT", "1000"))
    monthly_in = tokens_in * questions * 30
    monthly_out = tokens_out * questions * 30

    get_embeddings().embed_query("warmup")
    idle_rss = rss_mb()
    memory_limit = float(cost_cfg["memory_limit_mb"])
    projected_rss = idle_rss + peak_delta
    headroom = (memory_limit - projected_rss) / memory_limit * 100

    prices = {
        "llamaparse": os.getenv("PRICE_LLAMAPARSE_PER_PAGE"),
        "cohere_in": os.getenv("PRICE_COHERE_IN_PER_1M") or os.getenv("PRICE_IN_PER_1M"),
        "cohere_out": os.getenv("PRICE_COHERE_OUT_PER_1M") or os.getenv("PRICE_OUT_PER_1M"),
    }
    money = "set prices in .env for a money estimate"
    if all(prices.values()):
        try:
            lp_cost = all_pages * float(prices["llamaparse"])
            auto_cost = auto_pages * float(prices["llamaparse"])
            cohere_cost = (monthly_in + monthly_out) / 1_000_000 * (float(prices["cohere_in"]) + float(prices["cohere_out"]))
            money = f"parse_all={lp_cost:.2f} parse_auto={auto_cost:.2f} chat_month={cohere_cost:.2f}"
        except Exception:
            pass
    image_mb, image_note = _docker_size_mb()
    installed_mb = _installed_size_mb()
    extras_mb = sum(_package_size_mb(name) for name in ("markitdown", "pdfminer.six", "mammoth", "python-pptx", "openpyxl", "pandas"))
    rows = [
        ["scenario", f"docs={total_docs}", "", money],
        ["llama_pages_all", fmt_num(all_pages, 1), "", "everything via LlamaParse"],
        ["llama_pages_auto", fmt_num(auto_pages, 1), "", "PARSER_MODE=auto with key"],
        ["llama_pages_markitdown", "0", "", "markitdown only"],
        ["pages_saved", fmt_num(all_pages - auto_pages, 1), f"{((all_pages - auto_pages) / all_pages * 100) if all_pages else 0:.1f}%", "auto vs all"],
        ["local_cpu_s", fmt_num(cpu_total + embed_total, 1), "", "median per-page CPU + embeddings"],
        ["peak_rss_mb", fmt_num(projected_rss, 1), f"{headroom:.1f}% headroom", f"limit={int(memory_limit)}"],
        ["chat_tokens_per_question", f"{tokens_in:.0f}/{tokens_out:.0f}", "", char_note],
        ["monthly_tokens", f"{monthly_in:.0f}/{monthly_out:.0f}", f"qpd={questions}", f"daily_limit={daily_limit}" + (" EXCEEDS" if questions > daily_limit else "")],
        ["image_mb", fmt_num(image_mb, 1) if image_mb is not None else "n/a", "", image_note],
        ["installed_mb", fmt_num(installed_mb, 1), fmt_num(extras_mb, 1), "markitdown extras delta"],
        ["assumption", "pptx/xlsx page counts are estimates", "", "LlamaParse may count differently"],
    ]
    return {
        "suite": "cost",
        "table": make_table(["metric", "value", "extra", "note"], rows),
        "scenario": scenario,
        "prices_set": {key: bool(value) for key, value in prices.items()},
        "questions_per_day": questions,
        "daily_limit": daily_limit,
        "warnings": [],
    }


def routing_and_findings(report: dict) -> tuple[dict, list[str]]:
    table = make_table(
        ["extension", "recommended_backend", "reason"],
        [
            [".pdf", "auto (LlamaParse cached/approved, else MarkItDown)", "tables + real pages when available; quota-bound otherwise"],
            [".docx", "markitdown", "fast local tables, no quota"],
            [".pptx", "markitdown", "slide markers + tables, no quota"],
            [".xlsx", "markitdown", "sheet headings + tables, no quota"],
            [".html/.htm/.csv/.json/.xml", "markitdown", "local speed"],
            [".md/.txt", "local", "no conversion needed"],
        ],
    )
    page_hits = {}
    for suite in report.get("suites", []):
        for row in (suite.get("table") or {}).get("rows", []):
            if str(row[0]).startswith("page_experiment_"):
                note = str(row[-1])
                match = re.search(r"page_hit=([0-9.]+)", note)
                if match:
                    page_hits[str(row[0])] = float(match.group(1))
    whole = page_hits.get("page_experiment_whole", 0.0)
    split = page_hits.get("page_experiment_split", 0.0)
    page_line = f"PDF pages for citations: whole-file page_hit={whole:.3f}, per-page split={split:.3f}; split adds time for real page numbers."

    findings = [page_line]
    bottlenecks = []
    for suite in report.get("suites", []):
        for row in (suite.get("table") or {}).get("rows", []):
            if suite.get("suite") == "scale" and str(row[0]) in ("pdf_200", "docx_100", "pptx_60", "xlsx_50k"):
                bottlenecks.append((float(row[9] or 0), f"ingest {row[0]}"))
                bottlenecks.append((float(row[3] or 0), f"convert {row[0]}"))
    if bottlenecks:
        value, name = max(bottlenecks)
        findings.append(f"Biggest bottleneck: {name} at {value:.1f}s.")
    for suite in report.get("suites", []):
        if suite.get("suite") == "contention":
            for row in (suite.get("table") or {}).get("rows", []):
                if row[0] == "single_core" and row[5] not in ("n/a", "-", "not available"):
                    ratio = float(row[5])
                    findings.append(f"Single worker + 1 CPU degrades chat: p95 ratio {ratio:.2f}x." + (" YES" if ratio > 1.1 else " no"))
    findings.append("Smallest useful change (not applied): isolate parsing/embedding in a separate process or pool so the API event loop and embeddings stay responsive.")
    return table, findings[:8]


def parser_threshold_issues(report: dict, cfg: dict) -> list[str]:
    th = cfg["parser_thresholds"]
    issues = []
    if report.get("chroma_changed"):
        issues.append("FAIL chroma_db changed during benchmark")
    for suite in report.get("suites", []):
        name = suite.get("suite")
        if name == "convert":
            for row in (suite.get("table") or {}).get("rows", []):
                if row[0] == "fixture_pdf_50.pdf" and row[1] == "markitdown" and row[3] not in ("failed", "n/a"):
                    value = float(row[3])
                    if value > th["convert_50p_warm_s_max"]:
                        issues.append(f"FAIL convert_50p_warm_s={value:.2f} > {th['convert_50p_warm_s_max']}")
        if name == "scale":
            drift = suite.get("rss_drift_pct")
            if drift is not None and drift > th["rss_drift_pct_max"]:
                issues.append(f"FAIL rss_drift_pct={drift:.2f} > {th['rss_drift_pct_max']}")
        if name == "contention":
            if not suite.get("ready_never_false", True):
                issues.append("FAIL readiness flipped to false during ingest")
            limit = float(cfg["cost"]["memory_limit_mb"])
            peak = suite.get("peak_rss_mb") or 0
            if peak > limit * th["ingest_peak_rss_pct_limit_max"] / 100:
                issues.append(f"FAIL ingest_peak_rss_mb={peak:.1f} > {th['ingest_peak_rss_pct_limit_max']}% of {int(limit)}")
            for row in (suite.get("table") or {}).get("rows", []):
                if row[0] == "single_core" and row[5] not in ("n/a", "-", "not available"):
                    ratio = float(row[5])
                    if ratio > th["retrieval_p95_during_ingest_ratio_max"]:
                        issues.append(f"FAIL retrieval_p95_during_ingest_ratio={ratio:.2f} > {th['retrieval_p95_during_ingest_ratio_max']}")
    return issues


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="RAG benchmark suite")
    p.add_argument("--suite", choices=["convert", "scale", "contention", "cost", "ingest", "retrieval", "sweep", "e2e", "all", "legacy-all"], default="all")
    p.add_argument("--datasets", default=",".join(str(p) for p in DEFAULT_DATASETS))
    p.add_argument("--max-calls", type=int, default=35)
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--contention-seconds", type=int, default=60)
    p.add_argument("--measure-llamaparse", action="store_true")
    p.add_argument("--measure-pages", action="store_true")
    p.add_argument("--save-baseline", action="store_true")
    p.add_argument("--no-download", action="store_true")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    cfg = load_config()
    dataset_paths = [Path(p.strip()) for p in args.datasets.split(",") if p.strip()]
    dataset_paths = [p if p.is_absolute() else (ROOT / p) for p in dataset_paths]
    missing = [str(p) for p in dataset_paths if not p.exists()]
    if missing:
        print(f"Missing datasets: {missing}", file=sys.stderr)
        return 2
    if args.measure_llamaparse and os.getenv("CONFIRM_LLAMAPARSE", "").strip() != "1":
        print("CONFIRM_LLAMAPARSE=1 is required for --measure-llamaparse", file=sys.stderr)
        return 2
    if args.measure_llamaparse:
        print("WARNING: --measure-llamaparse allows network access for at most 6 pages total.")

    install_guards(args)
    legacy = {"ingest", "retrieval", "sweep", "e2e"}
    suites = [args.suite] if args.suite not in ("all", "legacy-all") else (
        ["ingest", "retrieval", "sweep", "e2e"] if args.suite == "legacy-all" else ["convert", "scale", "contention", "cost"]
    )
    fixtures = fixture_paths(Path(tempfile.mkdtemp(prefix="bench_fixtures_"))) if any(s not in legacy for s in suites) else {}
    chroma_before = snapshot_dir(ROOT / "chroma_db")
    report = {
        "meta": system_meta(cfg, dataset_paths),
        "config": cfg,
        "suites": [],
        "regressions": [],
        "counters": {},
    }
    fatal = None
    for sname in suites:
        try:
            if sname == "convert":
                report["suites"].append(suite_convert(args.runs, fixtures, args.measure_llamaparse))
            elif sname == "scale":
                report["suites"].append(suite_scale(args.runs, fixtures, args.measure_pages))
            elif sname == "contention":
                report["suites"].append(suite_contention(args.contention_seconds, fixtures))
            elif sname == "cost":
                report["suites"].append(suite_cost(cfg))
            elif sname == "ingest":
                report["suites"].append(suite_ingest(args.runs))
            elif sname == "retrieval":
                report["suites"].append(suite_retrieval(dataset_paths, args.runs))
            elif sname == "sweep":
                report["suites"].append(suite_sweep(dataset_paths, cfg, args.no_download))
            elif sname == "e2e":
                e2e = suite_e2e(dataset_paths, args.max_calls)
                report["suites"].append(e2e)
                report["cost_projection"] = cost_projection(e2e)
        except Exception as e:
            msg = str(e)
            report["suites"].append({"suite": sname, "error": msg, "traceback": traceback.format_exc(limit=8)})
            print(f"SUITE_ERROR {sname}: {msg}", file=sys.stderr)
            if any(x in msg.lower() for x in ["cohere_api_key", "401", "404", "missing key"]):
                fatal = msg
                break

    chroma_after = snapshot_dir(ROOT / "chroma_db")
    report["chroma_changed"] = chroma_before != chroma_after
    report["counters"] = {
        "cohere_calls": CALL_COUNTERS["cohere"],
        "llamaparse_calls": CALL_COUNTERS["llamaparse"],
        "llamaparse_pages": CALL_COUNTERS["llamaparse_pages"],
        "network_blocks": NETWORK_STATE["blocks"],
    }
    report["regressions"].extend(parser_threshold_issues(report, cfg))
    baseline = {}
    baseline_file = BASELINE_PATH if BASELINE_PATH.exists() else LEGACY_BASELINE_PATH
    if baseline_file.exists():
        try:
            baseline = json.loads(baseline_file.read_text(encoding="utf-8"))
        except Exception:
            baseline = {}
    report["regressions"].extend(compare_baseline(report, baseline, cfg))
    if any(s.get("table") for s in report["suites"]):
        report["recommendation"], report["findings"] = routing_and_findings(report)

    stamp = ts_utc()
    paths = write_reports(report, stamp)
    report["report_paths"] = paths
    Path(paths["json"]).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if args.save_baseline:
        BASELINE_PATH.write_text(json.dumps(build_baseline(report), indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"baseline_saved={BASELINE_PATH}")

    for s in report["suites"]:
        name = s.get("suite")
        if "error" in s:
            print(f"[{name}] ERROR: {s['error']}")
        elif s.get("table"):
            print_table(name, s["table"])
        elif name == "ingest":
            m = s["metrics"]
            print(f"[ingest] files={s['files']} chunks={s['chunks']} total_med={m['total_s']['median']:.3f}s chunks/s={m['chunks_per_s']}")
        elif name == "retrieval":
            print("[retrieval] k p50_ms p95_ms p99_ms qps")
            for k, v in s["per_k"].items():
                print(f"  {k:>1} {v['p50_ms']:.2f} {v['p95_ms']:.2f} {v['p99_ms']:.2f} {v['queries_per_s']:.2f}")
        elif name == "sweep":
            print(f"[sweep] rows={len(s.get('rows', []))}")
        elif name == "e2e":
            m = s.get("metrics", {})
            print(f"[e2e] calls={s.get('calls_used')}/{s.get('max_calls')} total_p95={m.get('total_p95_s')}")
    if report.get("recommendation"):
        print_table("routing recommendation", report["recommendation"])
    for line in report.get("findings", []):
        print(f"[finding] {line}")
    print("[counters] " + ", ".join(f"{k}={v}" for k, v in report["counters"].items()))
    print(f"chroma_db_changed={report['chroma_changed']}")
    for issue in report["regressions"]:
        print(issue)
    print(f"reports: {paths['md']} | {paths['json']} | {paths['csv']}")
    return 1 if report["regressions"] or fatal else 0


if __name__ == "__main__":
    raise SystemExit(main())
