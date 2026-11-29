"""Compare MarkItDown and LlamaParse on local compare_samples."""
from __future__ import annotations

import argparse
import contextlib
import difflib
import hashlib
import json
import os
import re
import socket
import sys
import tempfile
import time
import unicodedata
import zipfile
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

from langchain_chroma import Chroma
from langchain_core.documents import Document

from eval import run_eval
from eval.matcher import is_refusal, matches_all
from src import config as app_config
from src import ingest as ingest_module
from src import parser as parser_module
from src.chain import SYSTEM_PROMPT, build_answer_chain, format_docs
from src.config import COHERE_MODEL, EMBED_MODEL, RETRIEVER_K, get_embeddings
from src.markdown import join_pages

SAMPLE_DIR = ROOT / "compare_samples"
OUT_DIR = ROOT / "compare_out"
GT_PATH = SAMPLE_DIR / "ground_truth.json"
CONFIG_PATH = ROOT / "bench" / "bench_config.json"
EXTS = {".docx", ".pptx", ".xlsx", ".pdf", ".html", ".csv"}
VI_CHARS = set(
    "àáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ"
    "ÀÁẢÃẠẰẮẲẴẶẦẤẨẪẬÈÉẺẼẸỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌỒỐỔỖỘỜỚỞỠỢÙÚỦŨỤỪỨỬỮỰỲÝỶỸỴ"
    "ĂăÂâĐđÊêÔôƠơƯư"
)
MOJIBAKE = ("Ã", "Â", "â€", "ð", "áº", "Ââ", "Ã¡", "Ã¢")
NETWORK = {"scope": None, "blocks": []}
COUNTERS = {
    "llamaparse_pages": 0,
    "llamaparse_calls": 0,
    "cohere_calls": 0,
    "cohere_cache_hits": 0,
    "unexpected_network_blocks": 0,
}


class FatalProviderError(RuntimeError):
    pass


class BudgetExceeded(RuntimeError):
    pass


def make_table(headers, rows):
    return {"headers": list(headers), "rows": [list(row) for row in rows]}


def fmt(value, digits=3):
    if value is None or value == "":
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def print_table(title, table):
    headers = table["headers"]
    rows = [[fmt(cell) for cell in row] for row in table["rows"]]
    widths = [max(len(str(row[i])) for row in [headers, *rows]) for i in range(len(headers))]
    print(f"\n[{title}]")
    print("  ".join(str(h).ljust(widths[i]) for i, h in enumerate(headers)))
    print("  ".join("-" * width for width in widths))
    for row in rows:
        print("  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row)))


def md_table(title, table):
    headers = table["headers"]
    lines = ["", f"## {title}", "", "|" + "|".join(headers) + "|", "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in table["rows"]:
        lines.append("|" + "|".join(fmt(cell) for cell in row) + "|")
    return lines


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def snapshot(path: Path) -> dict:
    if not path.exists():
        return {}
    return {str(p.relative_to(path)): sha256(p) for p in sorted(path.rglob("*")) if p.is_file()}


def provider_code(text: str) -> str | None:
    lowered = str(text or "").lower()
    for code in ("401", "404", "429"):
        if re.search(rf"\b{code}\b", lowered) or f"provider_{code}" in lowered:
            return code
    return None


def install_network_guard() -> None:
    original_connect = socket.socket.connect
    original_create = socket.create_connection

    def blocked():
        NETWORK["blocks"].append(NETWORK["scope"] or "unexpected")
        COUNTERS["unexpected_network_blocks"] += 1
        raise FatalProviderError("unexpected network access blocked")

    def guarded_connect(self, address):
        if NETWORK["scope"] in ("llama", "answers"):
            return original_connect(self, address)
        return blocked()

    def guarded_create(address, *args, **kwargs):
        if NETWORK["scope"] in ("llama", "answers"):
            return original_create(address, *args, **kwargs)
        return blocked()

    socket.socket.connect = guarded_connect
    socket.create_connection = guarded_create


@contextlib.contextmanager
def network_scope(kind: str | None):
    previous = NETWORK["scope"]
    NETWORK["scope"] = kind
    try:
        yield
    finally:
        NETWORK["scope"] = previous


def canonical(text: str) -> str:
    value = unicodedata.normalize("NFC", str(text or ""))
    value = value.replace("\u00a0", " ").replace("\u2019", "'")
    value = re.sub(r"\s+", " ", value).lower()
    value = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", value)
    value = re.sub(r"(?<=\d),(?=\d{1,2}(?!\d))", ".", value)
    return value.strip()


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", str(text or ""))


def load_config() -> dict:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    cfg.setdefault("compare", {})
    cfg["compare"].setdefault("proposed", True)
    cfg["compare"].setdefault("table_fidelity_ratio_min", 0.9)
    cfg["compare"].setdefault("max_cohere_calls", 12)
    cfg["compare"].setdefault("max_llamaparse_pages", 10)
    return cfg


def ground_truth() -> tuple[dict, bool]:
    if not GT_PATH.is_file():
        return {}, False
    try:
        return json.loads(GT_PATH.read_text(encoding="utf-8")), True
    except (OSError, json.JSONDecodeError):
        return {}, False


def gt_entry(gt: dict, info: dict) -> dict:
    for key in (info["name"], info["stem"], f"{info['stem']}{info['ext']}"):
        if key in gt and isinstance(gt[key], dict):
            return gt[key]
    return {}


def estimate(info: dict, path: Path) -> tuple[int, str]:
    ext = info["ext"]
    try:
        if ext == ".pdf":
            from pypdf import PdfReader

            return len(PdfReader(str(path)).pages), "pypdf page count"
        if ext == ".pptx":
            from pptx import Presentation

            return len(Presentation(str(path)).slides), "python-pptx slide count"
        if ext == ".xlsx":
            from openpyxl import load_workbook

            book = load_workbook(path, read_only=True)
            count = len(book.sheetnames)
            book.close()
            return count, "openpyxl sheet count (sheets, not API pages)"
        if ext == ".docx":
            with zipfile.ZipFile(path) as archive:
                xml = archive.read("word/document.xml")
            return len(re.findall(rb'w:type="page"', xml)) + 1, "python-docx XML explicit page breaks + 1"
        return 1, "single local document (no page concept)"
    except Exception as exc:
        return 1, f"fallback=1 ({str(exc).splitlines()[0][:60]})"


def discover_files(gt: dict) -> list[dict]:
    files = []
    if SAMPLE_DIR.is_dir():
        for path in sorted(SAMPLE_DIR.iterdir()):
            if path.is_file() and path.suffix.lower() in EXTS:
                info = {
                    "name": path.name,
                    "stem": path.stem,
                    "ext": path.suffix.lower(),
                    "path": path,
                    "size": path.stat().st_size,
                }
                pages, method = estimate(info, path)
                entry = gt_entry(gt, info)
                info.update(
                    {
                        "est_pages": pages,
                        "est_method": method,
                        "private": bool(entry.get("private", False)),
                        "cases": [
                            {
                                "id": str(case.get("id", f"{info['stem']}-{index + 1}")),
                                "question": str(case.get("question", "")),
                                "expect_all": [str(value) for value in case.get("expect_all", [])],
                                "region": str(case.get("region", "other")),
                                "history": case.get("history", []) or [],
                            }
                            for index, case in enumerate(entry.get("cases", []) or [])
                            if isinstance(case, dict)
                        ],
                    }
                )
                files.append(info)
    return files


def template(files: list[dict], missing_names: list[str]) -> str:
    names = missing_names or [info["name"] for info in files]
    if not names:
        names = ["your_file.docx"]
    payload = {
        name: {
            "private": False,
            "cases": [
                {
                    "id": "case-1",
                    "question": "What should the answer contain?",
                    "expect_all": ["expected string from this file"],
                    "region": "table|header|footer|notes|sheet|formula|other",
                }
            ],
        }
        for name in names
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def preflight(files: list[dict], budget: int) -> tuple[dict, list[str]]:
    rows = []
    uploads = []
    total = 0
    for info in files:
        will_upload = not info["private"]
        if will_upload:
            uploads.append(f"{info['name']} ({info['est_pages']} pages)")
            total += info["est_pages"]
        rows.append(
            [
                info["name"],
                info["ext"],
                fmt(info["size"] / 1024, 1) + " KiB",
                info["est_pages"],
                info["est_method"],
                "yes" if info["private"] else "no",
                "yes" if will_upload else "no (MarkItDown only)",
            ]
        )
    table = make_table(
        ["file", "ext", "size", "est_pages", "method", "private", "would_upload"],
        rows,
    )
    print_table("preflight", table)
    print(f"preflight_total_llamaparse_pages={total}/{budget}")
    print("files_that_would_be_uploaded=" + (", ".join(uploads) if uploads else "none"))
    return table, uploads


def table_blocks(text: str) -> list[list[str]]:
    blocks = []
    current = []
    for line in text.splitlines():
        stripped = line.strip()
        is_row = stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2
        if is_row:
            current.append(stripped)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def table_stats(text: str) -> dict:
    blocks = table_blocks(text)
    rows = [row for block in blocks for row in block if not re.fullmatch(r"\|[\s:\-|]+\|", row)]
    cells = [cell.strip() for row in rows for cell in row.strip("|").split("|")]
    empty = sum(1 for cell in cells if not cell)
    return {
        "tables": len(blocks),
        "rows": len(rows),
        "max_columns": max((row.count("|") - 1 for row in rows), default=0),
        "empty_cell_ratio": empty / len(cells) if cells else None,
        "header_rows": [block[0] for block in blocks],
        "row_keys": [canonical(row) for row in rows],
    }


def expected_strings(files: list[dict], regions: tuple[str, ...] | None = None) -> list[str]:
    values = []
    for info in files:
        for case in info["cases"]:
            region = case.get("region", "").lower()
            if regions and not any(token in region for token in regions):
                continue
            values.extend(case.get("expect_all") or [])
    return values


def format_extras(path: Path) -> dict:
    ext = path.suffix.lower()
    extras: dict = {}
    try:
        if ext == ".pptx":
            from pptx import Presentation

            prs = Presentation(str(path))
            notes = []
            for slide in prs.slides:
                if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                    text = slide.notes_slide.notes_text_frame.text.strip()
                    if text:
                        notes.append(text)
            if notes:
                extras["speaker_notes"] = {"count": len(notes), "strings": notes[:50]}
            extras["slides"] = {"count": len(prs.slides), "strings": []}
        elif ext == ".xlsx":
            from openpyxl import load_workbook

            book = load_workbook(path, data_only=False)
            cached = load_workbook(path, data_only=True)
            merged = sum(len(sheet.merged_cells.ranges) for sheet in book.worksheets)
            formulas, dates, cached_values = [], [], []
            for sheet in book.worksheets:
                for row in sheet.iter_rows():
                    for cell in row:
                        if cell.data_type == "f":
                            formulas.append(str(cell.value))
                            value = cached[sheet.title][cell.coordinate].value
                            if value is not None:
                                cached_values.append(str(value))
                        elif cell.is_date and cell.value is not None:
                            dates.append(str(cell.value))
            extras["sheets"] = {"count": len(book.sheetnames), "strings": list(book.sheetnames)}
            if merged:
                extras["merged_cells"] = {"count": merged, "strings": []}
            if formulas:
                extras["formulas"] = {
                    "count": len(formulas),
                    "strings": formulas[:50],
                    "cached_values": cached_values[:50],
                }
            if dates:
                extras["dates"] = {"count": len(dates), "strings": dates[:50]}
            book.close()
            cached.close()
        elif ext == ".docx":
            from docx import Document

            doc = Document(str(path))
            headers = [p.text for section in doc.sections for p in section.header.paragraphs if p.text.strip()]
            footers = [p.text for section in doc.sections for p in section.footer.paragraphs if p.text.strip()]
            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())
                footnotes = []
                if "word/footnotes.xml" in names:
                    root = ET.fromstring(archive.read("word/footnotes.xml"))
                    footnotes = [node.text for node in root.iter() if node.tag.endswith("}t") and node.text]
                xml = archive.read("word/document.xml")
                inserted = len(re.findall(rb"<w:ins\b", xml))
                deleted = len(re.findall(rb"<w:del\b", xml))
            if headers:
                extras["headers"] = {"count": len(headers), "strings": headers[:50]}
            if footers:
                extras["footers"] = {"count": len(footers), "strings": footers[:50]}
            if footnotes:
                extras["footnotes"] = {"count": len(footnotes), "strings": footnotes[:50]}
            if inserted or deleted:
                extras["tracked_changes"] = {"count": inserted + deleted, "strings": [f"ins={inserted}", f"del={deleted}"]}
    except Exception as exc:
        extras["error"] = {"count": 1, "strings": [str(exc).splitlines()[0][:100]]}
    return extras


def extras_region(extras: dict, value: dict, text: str) -> dict:
    strings = list(value.get("strings") or [])
    strings.extend([str(item) for item in (value.get("cached_values") or [])])
    found = sum(1 for item in strings if canonical(item) in canonical(text))
    return {
        "present": value.get("count", 0),
        "expected_strings": len(strings),
        "expected_found": found,
    }


def structural_metrics(info: dict, backend: str, text: str, other_text: str | None) -> dict:
    stats = table_stats(text)
    expected = expected_strings([info])
    nfc_text = nfc(text)
    raw_found = [value for value in expected if value in text]
    nfc_found = [value for value in expected if nfc(value) in nfc_text]
    only_nfc = [value for value in nfc_found if value not in raw_found]
    table_expected = expected_strings([info], ("table", "cell"))
    table_found = [
        value
        for value in table_expected
        if any(canonical(value) in row for row in stats["row_keys"])
    ]
    number_expected = [value for value in expected if re.search(r"\d", value) and re.search(r"[,./-]", value)]
    number_found = [value for value in number_expected if value in text]
    vi_set = set(text) & VI_CHARS
    other_vi = set(other_text or "") & VI_CHARS if other_text is not None else None
    extras = info.get("extras", {})
    extra_results = {}
    for key, value in extras.items():
        if isinstance(value, dict) and "count" in value and value["count"]:
            extra_results[key] = extras_region(extras, value, text)
    return {
        "file": info["name"],
        "backend": backend,
        "chars": len(text),
        "tables": stats["tables"],
        "table_rows": stats["rows"],
        "max_columns": stats["max_columns"],
        "empty_cell_ratio": stats["empty_cell_ratio"],
        "headings": len(re.findall(r"^\s*#{1,6}\s+", text, re.M)),
        "list_items": len(re.findall(r"^\s*(?:[-*+]|\d+\.)\s+", text, re.M)),
        "expected_total": len(expected),
        "expected_recall_raw": len(raw_found) / len(expected) if expected else None,
        "expected_recall_nfc": len(nfc_found) / len(expected) if expected else None,
        "only_after_nfc": only_nfc,
        "table_fidelity": len(table_found) / len(table_expected) if table_expected else None,
        "table_expected_total": len(table_expected),
        "replacement_chars": text.count("\ufffd"),
        "mojibake_hits": sum(text.count(pattern) for pattern in MOJIBAKE),
        "vietnamese_letters": "".join(sorted(vi_set)),
        "vietnamese_lost": "".join(sorted(other_vi - vi_set)) if other_vi is not None else None,
        "vietnamese_extra": "".join(sorted(vi_set - other_vi)) if other_vi is not None else None,
        "number_expected": len(number_expected),
        "number_found": len(number_found),
        "number_format_recall": len(number_found) / len(number_expected) if number_expected else None,
        "header_rows": stats["header_rows"],
        "extras": extra_results,
    }


def structural_table(metrics: list[dict]) -> dict:
    rows = []
    for item in metrics:
        extra = ";".join(
            f"{key}:{value['expected_found']}/{value['expected_strings'] or value['present']}"
            for key, value in item["extras"].items()
        ) or "-"
        rows.append(
            [
                item["file"],
                item["backend"],
                item["chars"],
                item["tables"],
                item["table_rows"],
                item["max_columns"],
                fmt(item["empty_cell_ratio"], 2),
                item["headings"],
                item["list_items"],
                fmt(item["expected_recall_raw"], 2),
                fmt(item["expected_recall_nfc"], 2),
                item["replacement_chars"],
                item["mojibake_hits"],
                item["vietnamese_lost"] or "-",
                fmt(item["number_format_recall"], 2),
                extra,
            ]
        )
    return make_table(
        [
            "file",
            "backend",
            "chars",
            "tables",
            "rows",
            "max_cols",
            "empty%",
            "headings",
            "lists",
            "recall_raw",
            "recall_nfc",
            "repl",
            "mojibake",
            "vi_lost",
            "numbers",
            "extras",
        ],
        rows,
    )


def all_cases(files: list[dict]) -> list[dict]:
    cases = []
    for info in files:
        for case in info["cases"]:
            cases.append(
                {
                    **case,
                    "file": info["name"],
                    "ext": info["ext"],
                    "private": info["private"],
                }
            )
    return cases


def build_index(name: str, conversions: dict, root: Path) -> dict:
    docs = []
    for file_name, conversion in conversions.items():
        for doc in conversion["docs"]:
            metadata = {key: value for key, value in doc.metadata.items() if value is not None}
            metadata["source"] = file_name
            docs.append(Document(page_content=doc.page_content, metadata=metadata))
    chunks = ingest_module._split(docs, True)
    store = Chroma(
        collection_name=f"compare_{name}_{os.getpid()}_{int(time.time() * 1000)}",
        persist_directory=str(root / name),
        embedding_function=get_embeddings(),
        collection_metadata={"embed_model": EMBED_MODEL},
    )
    if chunks:
        ids = [ingest_module._chunk_id(chunk, index) for index, chunk in enumerate(chunks)]
        store.add_documents(chunks, ids=ids)
    return {
        "store": store,
        "chunks": chunks,
        "ids": ids if chunks else [],
        "header_rows": {
            file_name: [canonical(row) for row in conversion["metrics"]["header_rows"]]
            for file_name, conversion in conversions.items()
        },
    }


def _release(store) -> None:
    try:
        client = getattr(store, "_client", None)
        if client is not None and hasattr(client, "close"):
            client.close()
    except Exception:
        pass


def evidence_for_backend(index: dict, cases: list[dict]) -> dict:
    results = []
    for case in cases:
        expected = [canonical(value) for value in case["expect_all"] if value]
        if not expected:
            continue
        retrieved = index["store"].similarity_search_with_score(case["question"], k=RETRIEVER_K)
        texts = [doc.page_content for doc, _ in retrieved]
        canon_texts = [canonical(text) for text in texts]
        hits = [
            index + 1
            for index, text in enumerate(canon_texts)
            if all(value in text for value in expected)
        ]
        rank = hits[0] if hits else None
        header = False
        if rank:
            headers = index["header_rows"].get(case["file"], [])
            header = any(value in canon_texts[rank - 1] for value in headers)
        results.append(
            {
                "id": case["id"],
                "file": case["file"],
                "ext": case["ext"],
                "region": case.get("region", "other"),
                "rank": rank,
                "header_context": header,
                "chunks": texts,
            }
        )
    return {"cases": results}


def aggregate_evidence(results: list[dict], scope: str) -> dict:
    cases = [case for case in results if scope == "overall" or case[scope[0]] == scope[1]]
    n = len(cases)
    counts = {k: sum(1 for case in cases if case["rank"] and case["rank"] <= k) for k in (1, 3, 4)}
    header_n = sum(1 for case in cases if case["rank"] and case["header_context"])
    return {
        "scope": scope if isinstance(scope, str) else f"{scope[0]}={scope[1]}",
        "n": n,
        "hit@1": counts[1] / n if n else None,
        "hit@3": counts[3] / n if n else None,
        "hit@4": counts[4] / n if n else None,
        "mrr": sum(1 / case["rank"] for case in cases if case["rank"]) / n if n else None,
        "header_context": header_n / n if n else None,
    }


def evidence_table(aggregates: list[dict]) -> dict:
    rows = []
    for item in aggregates:
        rows.append(
            [
                item["scope"],
                item["backend"],
                item["n"],
                fmt(item["hit@1"], 2),
                fmt(item["hit@3"], 2),
                fmt(item["hit@4"], 2),
                fmt(item["mrr"], 2),
                fmt(item["header_context"], 2),
            ]
        )
    return make_table(["scope", "backend", "n", "hit@1", "hit@3", "hit@4", "mrr", "header_context"], rows)


class CallBudget:
    def __init__(self, limit: int):
        self.limit = limit
        self.used = 0

    def reserve(self) -> bool:
        if self.used >= self.limit:
            return False
        self.used += 1
        return True


def answer_cache_key(case: dict, backend: str, fingerprint: str, prompt_version: str) -> str:
    payload = dict(case)
    payload["backend"] = backend
    return run_eval._cache_key(payload, RETRIEVER_K, COHERE_MODEL, prompt_version, fingerprint)


def run_answers(
    cases: list[dict],
    indexes: dict,
    conversions: dict,
    budget_limit: int,
) -> dict:
    from src.config import require_api_key

    require_api_key()
    chain = build_answer_chain()
    prompt_version = hashlib.sha1(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:12]
    run_eval.CACHE_DIR = OUT_DIR / "eval_cache"
    budget = CallBudget(budget_limit)
    rows = []
    for backend in ("markitdown", "llamaparse"):
        index = indexes.get(backend)
        if not index:
            continue
        for case in cases:
            if backend == "llamaparse" and case["private"]:
                continue
            if not case["expect_all"]:
                continue
            retrieved = index["store"].similarity_search_with_score(case["question"], k=RETRIEVER_K)
            context = format_docs([doc for doc, _ in retrieved])
            fingerprint = hashlib.sha1(
                (
                    "|".join(index["ids"])
                    + "|"
                    + conversions[(case["file"], backend)]["sha256"]
                    + "|"
                    + backend
                ).encode("utf-8")
            ).hexdigest()[:16]
            key = answer_cache_key(case, backend, fingerprint, prompt_version)
            cached = run_eval._read_cache(key)
            if cached:
                answer = str(cached.get("answer", ""))
                COUNTERS["cohere_cache_hits"] += 1
                from_cache = True
            else:
                if not budget.reserve():
                    rows.append(
                        {
                            "backend": backend,
                            "id": case["id"],
                            "skipped": "budget",
                            "correct": False,
                            "false_refusal": False,
                            "from_cache": False,
                        }
                    )
                    continue
                try:
                    with network_scope("answers"):
                        response = chain.stream(
                            {
                                "context": context,
                                "chat_history": run_eval._history_messages(case.get("history") or []),
                                "question": case["question"],
                            }
                        )
                        answer = "".join(
                            getattr(chunk, "content", chunk) for chunk in response
                        )
                except Exception as exc:
                    code = provider_code(str(exc))
                    if code:
                        raise FatalProviderError(f"Cohere {code}") from exc
                    raise
                COUNTERS["cohere_calls"] += 1
                from_cache = False
                run_eval._write_cache(
                    key,
                    {
                        "question": case["question"],
                        "history": run_eval._canon_history(case.get("history") or []),
                        "model": COHERE_MODEL,
                        "k": RETRIEVER_K,
                        "prompt_version": prompt_version,
                        "index_fingerprint": fingerprint,
                        "answer": answer,
                        "usage": {},
                        "latency": 0.0,
                    },
                )
            rows.append(
                {
                    "backend": backend,
                    "id": case["id"],
                    "file": case["file"],
                    "region": case.get("region", "other"),
                    "answer": answer,
                    "correct": matches_all(answer, case["expect_all"]),
                    "false_refusal": is_refusal(answer) and bool(case["expect_all"]),
                    "from_cache": from_cache,
                    "skipped": "",
                }
            )
    return {"rows": rows, "calls": budget.used}


def answers_table(rows: list[dict]) -> dict:
    grouped = defaultdict(list)
    for row in rows:
        if not row.get("skipped"):
            grouped[row["backend"]].append(row)
    table_rows = []
    for backend, items in grouped.items():
        table_rows.append(
            [
                backend,
                len(items),
                sum(1 for item in items if item["correct"]),
                sum(1 for item in items if item["false_refusal"]),
                sum(1 for item in items if item["from_cache"]),
            ]
        )
    return make_table(
        ["backend", "n", "correct", "false_refusals", "cache_hits"],
        table_rows or [["-", 0, 0, 0, 0]],
    )


def verdicts(files: list[dict], conversions: dict, structural: dict, retrieval: dict, cfg: dict) -> list[dict]:
    thresholds = cfg["compare"]
    by_ext = defaultdict(list)
    for info in files:
        by_ext[info["ext"]].append(info)
    metrics_by_key = {(item["file"], item["backend"]): item for item in structural}
    evidence_by_backend = {
        backend: {case["id"]: case for case in retrieval[backend]["cases"]}
        for backend in retrieval
    }
    out = []
    for ext, infos in sorted(by_ext.items()):
        comparable = [info for info in infos if not info["private"] and conversions.get((info["name"], "llamaparse"), {}).get("usable")]
        cases = [case for info in infos if not info["private"] for case in info["cases"]]
        if not comparable:
            out.append(
                {
                    "ext": ext,
                    "backend": "no comparison",
                    "reason": "private files or no usable LlamaParse output",
                    "confidence": "low confidence (n=0)" if len(cases) < 3 else "n/a",
                    "cases": len(cases),
                }
            )
            continue
        recall = {}
        fidelity = {}
        hit4 = []
        problems = []
        for backend in ("markitdown", "llamaparse"):
            values = [
                metrics_by_key[(info["name"], backend)]["expected_recall_raw"]
                for info in comparable
                if metrics_by_key[(info["name"], backend)]["expected_recall_raw"] is not None
            ]
            recall[backend] = sum(values) / len(values) if values else None
            fidelity_values = [
                metrics_by_key[(info["name"], backend)]["table_fidelity"]
                for info in comparable
                if metrics_by_key[(info["name"], backend)]["table_fidelity"] is not None
            ]
            fidelity[backend] = sum(fidelity_values) / len(fidelity_values) if fidelity_values else None
            case_rows = [evidence_by_backend[backend][case["id"]] for case in cases if case["id"] in evidence_by_backend[backend]]
            hit4.append(sum(1 for case in case_rows if case["rank"] and case["rank"] <= 4) / len(case_rows) if case_rows else None)
        for info in comparable:
            value = metrics_by_key[(info["name"], "markitdown")]
            if value["mojibake_hits"] or value["vietnamese_lost"] not in (None, ""):
                problems.append(info["name"])
        m_recall, l_recall = recall["markitdown"], recall["llamaparse"]
        m_fid, l_fid = fidelity["markitdown"], fidelity["llamaparse"]
        m_hit, l_hit = hit4
        ratio_ok = True
        if m_fid is None or l_fid in (None, 0):
            ratio_ok = m_fid == l_fid
        else:
            ratio_ok = m_fid / l_fid >= thresholds["table_fidelity_ratio_min"]
        acceptable = (
            (m_recall is None and l_recall is None)
            or (m_recall is not None and l_recall is not None and m_recall >= l_recall)
            or (m_recall is not None and l_recall is None)
        ) and ratio_ok and ((m_hit is None and l_hit is None) or (m_hit or 0) >= (l_hit or 0)) and not problems
        reason = (
            f"recall={fmt(m_recall, 2)}/{fmt(l_recall, 2)} "
            f"fidelity={fmt(m_fid, 2)}/{fmt(l_fid, 2)} "
            f"hit@4={fmt(m_hit, 2)}/{fmt(l_hit, 2)}"
        )
        if problems:
            reason += "; " + ",".join(sorted({Path(name).name for name in problems})) + " mojibake/diacritics"
        confidence = "high" if len(cases) >= 3 else f"low confidence (n={len(cases)})"
        out.append(
            {
                "ext": ext,
                "backend": "markitdown" if acceptable else "llamaparse",
                "reason": reason,
                "confidence": confidence,
                "cases": len(cases),
            }
        )
    return out


def verdict_table(verdicts: list[dict]) -> dict:
    return make_table(
        ["extension", "recommended_backend", "reason", "confidence"],
        [[item["ext"], item["backend"], item["reason"], item["confidence"]] for item in verdicts]
        or [["-", "no comparison", "no files in compare_samples", "low confidence (n=0)"]],
    )


def diff_snippets(files: list[dict], conversions: dict, limit: int = 5) -> list[dict]:
    snippets = []
    for info in files:
        markitdown = conversions.get((info["name"], "markitdown"), {}).get("text", "")
        llamaparse = conversions.get((info["name"], "llamaparse"), {}).get("text", "")
        if not markitdown or not llamaparse:
            continue
        md_blocks, lp_blocks = table_blocks(markitdown), table_blocks(llamaparse)
        if md_blocks and lp_blocks:
            left, right = md_blocks[0], lp_blocks[0]
            reason = "first table block"
        else:
            a, b = markitdown.splitlines(), llamaparse.splitlines()
            matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
            opcodes = [op for op in matcher.get_opcodes() if op[0] != "equal"]
            if not opcodes:
                continue
            op = sorted(opcodes, key=lambda item: max(item[2] - item[1], item[4] - item[3]), reverse=True)[0]
            left, right = a[op[1] : op[1] + 12], b[op[3] : op[3] + 12]
            reason = f"diff lines {op[1] + 1}-{op[2]}"
        snippets.append(
            {
                "file": info["name"],
                "reason": reason,
                "markitdown": left[:12],
                "llamaparse": right[:12],
            }
        )
        if len(snippets) >= limit:
            break
    return snippets


def findings(report: dict) -> list[str]:
    lines = []
    for item in report["verdict"]:
        if item["backend"] == "markitdown":
            lines.append(f"MarkItDown is enough for {item['ext']}: {item['reason']}.")
        elif item["backend"] == "llamaparse":
            lines.append(f"Use LlamaParse for {item['ext']}: {item['reason']}.")
    missing = report.get("missing_ground_truth") or []
    if missing:
        lines.append(f"No ground truth/cases for {', '.join(missing)}; structural metrics only.")
    if not report["tables"]["preflight"]["rows"]:
        lines.append("compare_samples/ has no files; add files plus ground_truth.json to compare.")
    if COUNTERS["llamaparse_pages"]:
        lines.append(f"LlamaParse pages used={COUNTERS['llamaparse_pages']}; rerun should use 0 from cache.")
    lines.append("Check by eye: table headers beside cell answers, Vietnamese diacritics, number separators/dates.")
    return lines[:6]


def write_report(report: dict) -> tuple[Path, Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = OUT_DIR / "report.json"
    md_path = OUT_DIR / "report.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# Parser comparison report", "", "## Counters"]
    lines.append("- " + ", ".join(f"{key}={value}" for key, value in report["counters"].items()))
    lines += ["", f"chroma_db_changed={report['chroma_changed']}"]
    for title, table in report["tables"].items():
        lines += md_table(title, table)
    lines += ["", "## Diff snippets"]
    for snippet in report["snippets"]:
        lines += ["", f"### {snippet['file']} — {snippet['reason']}", "", "```md"]
        lines += list(snippet["markitdown"])
        lines += ["```", "", "```md"]
        lines += list(snippet["llamaparse"])
        lines += ["```"]
    lines += ["", "## Findings", *[f"- {line}" for line in report["findings"]]]
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return md_path, json_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Compare MarkItDown and LlamaParse on local files")
    parser.add_argument("--answers", action="store_true", help="Run up to 12 real Cohere answers")
    args = parser.parse_args(argv)

    cfg = load_config()
    compare_cfg = cfg["compare"]
    page_budget = int(os.getenv("COMPARE_MAX_LLAMAPARSE_PAGES", compare_cfg["max_llamaparse_pages"]))
    answer_budget = int(compare_cfg["max_cohere_calls"])
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    run_eval.CACHE_DIR = OUT_DIR / "eval_cache"
    parse_cache = OUT_DIR / "parse_cache"
    parse_cache.mkdir(parents=True, exist_ok=True)

    before = snapshot(ROOT / "chroma_db")
    install_network_guard()
    gt, gt_exists = ground_truth()
    files = discover_files(gt)
    preflight_table, uploads = preflight(files, page_budget)
    confirm = os.getenv("CONFIRM_LLAMAPARSE", "").strip() == "1"
    print(f"proposed_thresholds=recall>=llamaparse,table_fidelity>={compare_cfg['table_fidelity_ratio_min']},hit@4>=llamaparse,no_mojibake_or_lost_diacritics")
    if not confirm:
        print("ABORT: CONFIRM_LLAMAPARSE=1 is required before any LlamaParse upload.")
        print("files_that_would_be_uploaded=" + (", ".join(uploads) if uploads else "none"))
        return 2
    total_pages = sum(info["est_pages"] for info in files if not info["private"])
    if total_pages > page_budget:
        print(f"ABORT: estimated LlamaParse pages {total_pages} exceed budget {page_budget}.")
        print("files_that_would_be_uploaded=" + (", ".join(uploads) if uploads else "none"))
        return 2
    if args.answers and answer_budget < 1:
        print("ABORT: max_cohere_calls must be >=1 when --answers is used.")
        return 2

    missing_gt = [
        info["name"]
        for info in files
        if not info["cases"] or not any(case["expect_all"] for case in info["cases"])
    ]
    if not gt_exists or missing_gt:
        print("GROUND_TRUTH_TEMPLATE (fill manually; no answers guessed):")
        print(template(files, missing_gt if gt_exists else []))

    conversions: dict[tuple[str, str], dict] = {}
    structural = []
    with tempfile.TemporaryDirectory(
        prefix="compare_parsers_", dir=OUT_DIR, ignore_cleanup_errors=True
    ) as tmp:
        root = Path(tmp)
        data = root / "data"
        uploads_dir = root / "uploads"
        markdown_dir = root / "markdown"
        for path in (data, uploads_dir, markdown_dir):
            path.mkdir(parents=True, exist_ok=True)
        staged = {}
        for info in files:
            target = data / info["name"]
            target.write_bytes(info["path"].read_bytes())
            staged[info["name"]] = target
            info["extras"] = format_extras(info["path"])
            info["sha256"] = sha256(info["path"])

        saved = []
        for module, name, value in (
            (app_config, "DATA_DIR", data),
            (app_config, "UPLOAD_DIR", uploads_dir),
            (app_config, "MARKDOWN_DIR", markdown_dir),
            (parser_module, "CACHE_DIR", parse_cache),
        ):
            saved.append((module, name, getattr(module, name)))
            setattr(module, name, value)
        try:
            for info in files:
                for backend in ("markitdown", "llamaparse"):
                    out_path = OUT_DIR / info["stem"] / f"{backend}.md"
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    path = staged[info["name"]]
                    cache_hit = parser_module.has_cache(path, backend)
                    skipped = backend == "llamaparse" and info["private"]
                    if skipped:
                        out_path.write_text("<!-- skipped: private file; LlamaParse not called -->\n", encoding="utf-8")
                        conversions[(info["name"], backend)] = {
                            "docs": [],
                            "text": "",
                            "seconds": 0.0,
                            "chars": 0,
                            "cache_hit": False,
                            "api_pages": 0,
                            "usable": False,
                            "status": "private-skip",
                            "sha256": info["sha256"],
                        }
                        continue
                    if backend == "llamaparse" and not cache_hit:
                        remaining = page_budget - COUNTERS["llamaparse_pages"]
                        if info["est_pages"] > remaining:
                            out_path.write_text("<!-- skipped: LlamaParse page budget exhausted -->\n", encoding="utf-8")
                            conversions[(info["name"], backend)] = {
                                "docs": [],
                                "text": "",
                                "seconds": 0.0,
                                "chars": 0,
                                "cache_hit": False,
                                "api_pages": 0,
                                "usable": False,
                                "status": "budget-skip",
                                "sha256": info["sha256"],
                            }
                            continue
                    started = time.perf_counter()
                    try:
                        with network_scope("llama" if backend == "llamaparse" else None):
                            docs = parser_module.convert(
                                path,
                                backend,
                                pages=info["est_pages"],
                                source=info["name"],
                                allow_data_dir=True,
                            )
                    except FatalProviderError as exc:
                        print(f"STOP: {exc}")
                        return 2
                    except Exception as exc:
                        code = provider_code(str(exc))
                        if code:
                            print(f"STOP: LlamaParse provider error {code}: {exc}")
                            return 2
                        raise
                    seconds = time.perf_counter() - started
                    text = join_pages([(doc.metadata.get("page"), doc.page_content) for doc in docs])
                    out_path.write_text(text, encoding="utf-8")
                    fallback = str(getattr(docs, "fallback_reason", "") or "")
                    code = provider_code(fallback)
                    if code:
                        print(f"STOP: LlamaParse provider error {code}: {fallback}")
                        return 2
                    actual_parser = docs[0].metadata.get("parser") if docs else backend
                    usable = bool(docs) and (backend == "markitdown" or actual_parser == "llamaparse")
                    api_pages = 0
                    if backend == "llamaparse" and not cache_hit and usable:
                        remaining = page_budget - COUNTERS["llamaparse_pages"]
                        if len(docs) > remaining:
                            print(
                                f"STOP: LlamaParse returned {len(docs)} pages exceeding remaining budget {remaining}."
                            )
                            return 2
                        api_pages = len(docs)
                        COUNTERS["llamaparse_pages"] += api_pages
                        COUNTERS["llamaparse_calls"] += 1
                    conversions[(info["name"], backend)] = {
                        "docs": docs,
                        "text": text,
                        "seconds": seconds,
                        "chars": len(text),
                        "cache_hit": cache_hit,
                        "api_pages": api_pages,
                        "usable": usable,
                        "status": fallback or ("ok" if usable else "empty"),
                        "sha256": info["sha256"],
                    }
            if NETWORK["blocks"]:
                print(f"STOP: unexpected network access: {NETWORK['blocks']}")
                return 2

            cases = all_cases(files)
            other_texts = {
                (info["name"], "markitdown"): conversions[(info["name"], "llamaparse")]["text"]
                for info in files
            }
            other_texts.update(
                {
                    (info["name"], "llamaparse"): conversions[(info["name"], "markitdown")]["text"]
                    for info in files
                }
            )
            for info in files:
                for backend in ("markitdown", "llamaparse"):
                    conversion = conversions[(info["name"], backend)]
                    item = structural_metrics(
                        info,
                        backend,
                        conversion["text"],
                        other_texts[(info["name"], backend)],
                    )
                    conversion["metrics"] = item
                    structural.append(item)

            retrieval = {}
            indexes = {}
            for backend in ("markitdown", "llamaparse"):
                backend_conversions = {
                    name: value for (name, key), value in conversions.items() if key == backend and value["usable"]
                }
                indexes[backend] = build_index(backend, backend_conversions, root)
                backend_cases = (
                    cases
                    if backend == "markitdown"
                    else [case for case in cases if not case["private"]]
                )
                retrieval[backend] = evidence_for_backend(indexes[backend], backend_cases)

            answers = {"rows": [], "calls": 0}
            if args.answers:
                try:
                    answers = run_answers(cases, indexes, conversions, answer_budget)
                except FatalProviderError as exc:
                    print(f"STOP: {exc}")
                    return 2
            for index in indexes.values():
                _release(index["store"])
        finally:
            for module, name, value in reversed(saved):
                setattr(module, name, value)

    after = snapshot(ROOT / "chroma_db")
    chroma_changed = before != after
    aggregates = []
    for backend in ("markitdown", "llamaparse"):
        results = retrieval[backend]["cases"]
        aggregates.append({"backend": backend, **aggregate_evidence(results, "overall")})
        for region in sorted({case["region"] for case in results}):
            aggregates.append({"backend": backend, **aggregate_evidence(results, ("region", region))})
        for ext in sorted({case["ext"] for case in results}):
            aggregates.append({"backend": backend, **aggregate_evidence(results, ("ext", ext))})

    verdict_rows = verdicts(files, conversions, structural, retrieval, cfg)
    snippets = diff_snippets(files, conversions)
    report = {
        "meta": {
            "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "ground_truth_exists": gt_exists,
            "confirm_llamaparse": confirm,
            "answers_requested": bool(args.answers),
            "proposed_thresholds": compare_cfg,
        },
        "counters": dict(COUNTERS),
        "chroma_changed": chroma_changed,
        "missing_ground_truth": missing_gt,
        "ground_truth_template": template(files, missing_gt if gt_exists else []),
        "tables": {
            "preflight": preflight_table,
            "structural": structural_table(structural),
            "evidence retrieval": evidence_table(aggregates),
            "answers": answers_table(answers["rows"]) if args.answers else make_table(["backend", "n", "correct", "false_refusals", "cache_hits"], [["-", 0, 0, 0, 0]]),
            "verdict / routing": verdict_table(verdict_rows),
        },
        "snippets": snippets,
        "verdict": verdict_rows,
        "answers": answers,
        "conversions": {
            f"{name}:{backend}": {
                key: value
                for key, value in data.items()
                if key not in ("docs", "metrics")
            }
            for (name, backend), data in conversions.items()
        },
        "structural_metrics": structural,
        "evidence": retrieval,
    }
    report["findings"] = findings(report)
    md_path, json_path = write_report(report)

    print(f"pages_uploads_used={COUNTERS['llamaparse_pages']}/{page_budget} uploads={len(uploads)}/{len(files)}")
    print("counters=" + ", ".join(f"{key}={value}" for key, value in COUNTERS.items()))
    print_table("structural", report["tables"]["structural"])
    print_table("evidence retrieval", report["tables"]["evidence retrieval"])
    if args.answers:
        print_table("answers", report["tables"]["answers"])
    print_table("verdict / routing", report["tables"]["verdict / routing"])
    for snippet in snippets:
        print(f"\n[diff {snippet['file']} — {snippet['reason']}]")
        print("--- markitdown")
        print("\n".join(snippet["markitdown"]))
        print("+++ llamaparse")
        print("\n".join(snippet["llamaparse"]))
    for line in report["findings"]:
        print(f"[finding] {line}")
    print(f"chroma_db_changed={chroma_changed}")
    print(f"report: {md_path} | {json_path}")
    return 1 if chroma_changed or COUNTERS["unexpected_network_blocks"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
