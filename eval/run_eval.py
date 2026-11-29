"""Offline retrieval + LLM answer evaluation CLI for the RAG chatbot."""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from langchain_core.documents import Document

from eval.matcher import (
    invented_details,
    is_refusal,
    matches_all,
    matches_any,
    normalize,
)
from src.config import COHERE_MODEL, DATA_DIR, EMBED_MODEL, TEST_DATA_DIR

EVAL_DIR = Path(__file__).resolve().parent
BASE_DIR = EVAL_DIR.parent
DATASET_PATH = EVAL_DIR / "dataset.jsonl"
BASELINE_PATH = EVAL_DIR / "baseline.json"
REPORTS_DIR = EVAL_DIR / "reports"
CACHE_DIR = BASE_DIR / ".eval_cache"
KS = (1, 3, 4, 6)
STAGES = ("retrieval", "answer", "all")
TYPE_ORDER = (
    "fact",
    "paraphrase",
    "reasoning",
    "calc",
    "multi",
    "trap",
    "outdated",
    "disambig",
    "table",
    "footnote",
    "followup",
    "oos",
)

THRESHOLDS = (
    ("hit@4", 0.90, ">="),
    ("answer_accuracy", 0.85, ">="),
    ("refusal_accuracy", 1.00, "=="),
    ("trap_pass_rate", 1.00, "=="),
)


def _ordered_types(types) -> list[str]:
    present = set(types)
    ordered = [name for name in TYPE_ORDER if name in present]
    ordered.extend(sorted(present - set(TYPE_ORDER)))
    return ordered


class BudgetExceeded(Exception):
    pass


class Budget:
    """Count LLM calls, stop at max_calls, and pause between calls."""

    def __init__(self, max_calls: int):
        self.max_calls = max(0, int(max_calls))
        self.used = 0
        self.last_call = None

    def call(self, func):
        if self.used >= self.max_calls:
            raise BudgetExceeded
        if self.last_call is not None:
            wait = 1.0 - (time.perf_counter() - self.last_call)
            if wait > 0:
                time.sleep(wait)
        self.used += 1
        self.last_call = time.perf_counter()
        return func()


def load_dataset(path: Path = DATASET_PATH) -> list[dict]:
    cases = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            case = json.loads(line)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"Invalid JSON on {path}:{line_no}: {exc}") from exc
        case.setdefault("history", [])
        case.setdefault("expect_all", [])
        case.setdefault("expect_any", [])
        case.setdefault("expect_sources", [])
        case.setdefault("expect_page", None)
        case.setdefault("must_refuse", False)
        case.setdefault("type", "fact")
        cases.append(case)
    return cases


def case_available(case: dict) -> tuple[bool, str]:
    for source in case.get("expect_sources") or []:
        if not any((root / source).is_file() for root in (TEST_DATA_DIR, DATA_DIR)):
            return False, f"missing source: {source}"
    return True, ""


def index_fingerprint(store) -> tuple[str, int]:
    ids = sorted(store.get(include=[]).get("ids") or [])
    digest = hashlib.sha1("\n".join(ids).encode("utf-8")).hexdigest()
    return digest, len(ids)


def _retrieve(store, question: str, k: int) -> list[dict]:
    results = store.similarity_search_with_score(question, k=k)
    chunks = []
    for doc, distance in results:
        raw = float(distance)
        similarity = max(0.0, min(1.0, 1.0 - raw / 2.0))
        source = doc.metadata.get("source", "unknown")
        chunks.append(
            {
                "source": Path(source).name,
                "page": doc.metadata.get("page"),
                "score": similarity,
                "distance": raw,
                "text": doc.page_content,
            }
        )
    return chunks


def _relevant(chunk: dict, case: dict) -> bool:
    names = {Path(name).name.lower() for name in case.get("expect_sources") or []}
    if Path(chunk.get("source", "")).name.lower() not in names:
        return False
    page = case.get("expect_page")
    if page is not None:
        if chunk.get("page") is None:
            return False
        return str(chunk["page"]).strip() == str(page).strip()
    return True


def percentile(values: list[float], p: float):
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * p
    low = int(index)
    high = min(low + 1, len(ordered) - 1)
    fraction = index - low
    return ordered[low] + (ordered[high] - ordered[low]) * fraction


def _new_totals(ks):
    return {
        k: {
            "n": 0,
            "hits": 0,
            "mrr": 0.0,
            "sim": 0.0,
            "sim_n": 0,
            "page_n": 0,
            "page_hits": 0,
        }
        for k in ks
    }


def _finalize_retrieval(totals: dict, ks) -> tuple[dict, dict]:
    metrics = {}
    counts = {}
    for k in ks:
        bucket = totals[k]
        n = bucket["n"]
        counts[f"cases@{k}"] = n
        counts[f"page_cases@{k}"] = bucket["page_n"]
        metrics[f"hit@{k}"] = bucket["hits"] / n if n else None
        metrics[f"mrr@{k}"] = bucket["mrr"] / n if n else None
        metrics[f"first_rel_sim@{k}"] = (
            bucket["sim"] / bucket["sim_n"] if bucket["sim_n"] else None
        )
        metrics[f"page_hit@{k}"] = (
            bucket["page_hits"] / bucket["page_n"] if bucket["page_n"] else None
        )
    return metrics, counts


def run_retrieval(store, cases: list[dict], ks) -> dict:
    ks = sorted(set(ks))
    max_k = max(ks)
    totals = _new_totals(ks)
    per_type_totals: dict[str, dict] = {
        case.get("type", "fact"): _new_totals(ks) for case in cases
    }
    per_case: dict[str, dict] = {}
    oos_scores: list[float] = []
    skipped: list[dict] = []

    for case in cases:
        available, reason = case_available(case)
        if not available:
            skipped.append({"id": case["id"], "reason": reason})
            per_case[case["id"]] = {"retrieved": [], "skipped": reason}
            continue

        retrieved = _retrieve(store, case["question"], max_k)
        entry = {"retrieved": retrieved}

        if case.get("must_refuse"):
            top1 = retrieved[0]["score"] if retrieved else 0.0
            oos_scores.append(top1)
            entry.update({"skip_reason": "oos", "top1_score": top1})
            per_case[case["id"]] = entry
            continue

        if not (case.get("expect_sources") or []):
            entry["skip_reason"] = "no expected source"
            per_case[case["id"]] = entry
            continue

        ranks = [
            index + 1
            for index, chunk in enumerate(retrieved)
            if _relevant(chunk, case)
        ]
        first_rank = ranks[0] if ranks else None
        page_case = case.get("expect_page") is not None
        entry.update({"first_rank": first_rank, "page_case": page_case})
        case_type = case.get("type", "fact")
        type_totals = per_type_totals.setdefault(case_type, _new_totals(ks))
        for k in ks:
            for bucket in (totals[k], type_totals[k]):
                bucket["n"] += 1
                if page_case:
                    bucket["page_n"] += 1
                if first_rank is not None and first_rank <= k:
                    bucket["hits"] += 1
                    bucket["mrr"] += 1.0 / first_rank
                    bucket["sim"] += retrieved[first_rank - 1]["score"]
                    bucket["sim_n"] += 1
                    if page_case:
                        bucket["page_hits"] += 1
        per_case[case["id"]] = entry

    metrics, counts = _finalize_retrieval(totals, ks)
    per_type = {}
    for case_type, type_totals in per_type_totals.items():
        type_metrics, type_counts = _finalize_retrieval(type_totals, ks)
        per_type[case_type] = {"metrics": type_metrics, "counts": type_counts}

    oos = {
        "n": len(oos_scores),
        "min": min(oos_scores) if oos_scores else None,
        "p50": percentile(oos_scores, 0.5),
        "max": max(oos_scores) if oos_scores else None,
    }
    return {
        "metrics": metrics,
        "counts": counts,
        "per_type": per_type,
        "per_case": per_case,
        "oos_top1": oos,
        "skipped": skipped,
    }


def _canon_history(history) -> list[list[str]]:
    canonical = []
    for item in history or []:
        if isinstance(item, dict):
            canonical.append(
                [str(item.get("role", "user")), str(item.get("content", ""))]
            )
        else:
            canonical.append(["user", str(item)])
    return canonical


def _history_messages(history):
    from langchain_core.messages import AIMessage, HumanMessage

    messages = []
    for item in history or []:
        if isinstance(item, dict):
            role = str(item.get("role", "user"))
            content = str(item.get("content", ""))
        else:
            role, content = "user", str(item)
        messages.append(
            HumanMessage(content=content)
            if role == "user"
            else AIMessage(content=content)
        )
    return messages


def _cache_key(case, k, model, prompt_version, fingerprint) -> str:
    raw = json.dumps(
        {
            "question": case["question"],
            "history": _canon_history(case.get("history")),
            "model": model,
            "k": k,
            "prompt_version": prompt_version,
            "index_fingerprint": fingerprint,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _read_cache(key: str):
    path = CACHE_DIR / f"{key}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _write_cache(key: str, payload: dict) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / f"{key}.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temp.replace(path)


def _content(response) -> str:
    content = getattr(response, "content", response)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
        return "".join(parts) if parts else str(content)
    return str(content)


def _usage(response) -> dict:
    usage = getattr(response, "usage_metadata", None) or {}
    if not usage:
        metadata = getattr(response, "response_metadata", None) or {}
        usage = metadata.get("token_usage") or metadata.get("usage") or {}
    return {
        "input_tokens": int(
            usage.get("input_tokens") or usage.get("prompt_tokens") or 0
        ),
        "output_tokens": int(
            usage.get("output_tokens") or usage.get("completion_tokens") or 0
        ),
    }


def _invoke_chain(chain, payload, budget: Budget):
    def invoke():
        started = time.perf_counter()
        response = chain.invoke(payload)
        return response, time.perf_counter() - started

    return budget.call(invoke)


def _judge(llm, question: str, answer: str, context: str, budget: Budget) -> dict:
    prompt = (
        "You are a strict faithfulness judge. Decide whether the answer is fully "
        "supported by the retrieved context. Do not use outside knowledge.\n"
        'Return ONLY JSON: {"faithful": 0 or 1, "reason": "..."}\n\n'
        f"Question:\n{question}\n\nContext:\n{context}\n\nAnswer:\n{answer}\n"
    )

    def invoke():
        started = time.perf_counter()
        response = llm.invoke(prompt)
        return response, time.perf_counter() - started

    response, _ = budget.call(invoke)
    text = _content(response)
    match = re.search(r"\{.*?\}", text, re.DOTALL)
    if not match:
        return {"faithful": 0, "reason": "unparseable judge output"}
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return {"faithful": 0, "reason": "unparseable judge output"}
    faithful = int(data.get("faithful", 0))
    return {"faithful": 1 if faithful == 1 else 0, "reason": str(data.get("reason", ""))}


def _docs_from_chunks(chunks: list[dict]) -> list[Document]:
    docs = []
    for chunk in chunks:
        metadata = {"source": chunk["source"]}
        if chunk.get("page") is not None:
            metadata["page"] = chunk["page"]
        docs.append(Document(page_content=chunk["text"], metadata=metadata))
    return docs


def _score_case(case: dict, answer: str, retrieved: list[dict], context: str) -> dict:
    text = answer or ""
    sources = case.get("expect_sources") or []
    retrieved_names = {Path(c["source"]).name.lower() for c in retrieved}
    retrieval_hit = (
        any(_relevant(chunk, case) for chunk in retrieved) if sources else True
    )

    if case.get("must_refuse"):
        refusal = is_refusal(text)
        invented = (
            invented_details(text, case["question"], context) if refusal else False
        )
        passed = refusal and not invented
        return {
            "passed": passed,
            "correct": passed,
            "refusal_ok": passed,
            "citation_ok": None,
            "content_ok": None,
            "retrieval_hit": None,
            "refusal": refusal,
            "invented": invented,
            "cause": None if passed else "hallucination",
        }

    refusal = is_refusal(text)
    content_ok = matches_all(text, case.get("expect_all")) and matches_any(
        text, case.get("expect_any")
    )
    citation_ok = True
    if sources:
        norm_answer = normalize(text)
        cited = any(
            normalize(Path(source).name) in norm_answer
            or normalize(Path(source).stem) in norm_answer
            for source in sources
        )
        source_retrieved = any(
            Path(source).name.lower() in retrieved_names for source in sources
        )
        citation_ok = cited and source_retrieved

    passed = (not refusal) and content_ok and citation_ok
    if passed:
        cause = None
    elif refusal:
        cause = "false_refusal"
    elif sources and not retrieval_hit:
        cause = "retrieval_miss"
    elif not content_ok:
        hallucinated = case.get("type") == "trap" or invented_details(
            text, case["question"], context
        )
        if case.get("type") == "calc" and retrieval_hit:
            cause = "generation_error (calc)"
        else:
            cause = "hallucination" if hallucinated else "generation_error"
    else:
        cause = "citation_error"

    return {
        "passed": passed,
        "correct": content_ok and not refusal,
        "refusal_ok": not refusal,
        "citation_ok": citation_ok,
        "content_ok": content_ok,
        "retrieval_hit": retrieval_hit,
        "refusal": refusal,
        "invented": False,
        "cause": cause,
    }


def run_answer(
    store,
    cases: list[dict],
    retrieval: dict,
    k: int,
    max_calls: int,
    judge: bool,
    no_cache: bool,
    fingerprint: str,
) -> dict:
    from src.chain import SYSTEM_PROMPT, build_answer_chain, format_docs
    from src.config import get_llm, require_api_key

    require_api_key()
    chain = build_answer_chain()
    judge_llm = get_llm() if judge else None
    prompt_version = hashlib.sha1(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:12]
    budget = Budget(max_calls)

    results = []
    cache_hits = 0
    aborted = False
    stop = False

    for case in cases:
        available, reason = case_available(case)
        if not available:
            results.append(
                {
                    "id": case["id"],
                    "type": case["type"],
                    "question": case["question"],
                    "must_refuse": case.get("must_refuse", False),
                    "skipped": True,
                    "skip_reason": reason,
                }
            )
            continue
        if stop:
            results.append(
                {
                    "id": case["id"],
                    "type": case["type"],
                    "question": case["question"],
                    "must_refuse": case.get("must_refuse", False),
                    "not_run": True,
                    "skip_reason": "max calls reached",
                }
            )
            continue

        entry = retrieval["per_case"].get(case["id"], {"retrieved": []})
        retrieved = (entry.get("retrieved") or [])[:k]
        context = format_docs(_docs_from_chunks(retrieved))
        key = _cache_key(case, k, COHERE_MODEL, prompt_version, fingerprint)
        cached = None if no_cache else _read_cache(key)

        answer = ""
        usage = {"input_tokens": 0, "output_tokens": 0}
        latency = 0.0
        from_cache = False
        error = None
        judge_result = None

        if cached:
            from_cache = True
            cache_hits += 1
            answer = str(cached.get("answer", ""))
            usage = cached.get("usage") or usage
            latency = float(cached.get("latency") or 0.0)
        else:
            try:
                response, latency = _invoke_chain(
                    chain,
                    {
                        "context": context,
                        "chat_history": _history_messages(case.get("history")),
                        "question": case["question"],
                    },
                    budget,
                )
                answer = _content(response)
                usage = _usage(response)
            except BudgetExceeded:
                aborted = True
                stop = True
                results.append(
                    {
                        "id": case["id"],
                        "type": case["type"],
                        "question": case["question"],
                        "must_refuse": case.get("must_refuse", False),
                        "not_run": True,
                        "skip_reason": "max calls reached",
                    }
                )
                continue
            except Exception as exc:
                error = str(exc)
                answer = ""

        if judge and not case.get("must_refuse") and not error:
            if from_cache and cached and cached.get("judge") is not None:
                judge_result = cached.get("judge")
            else:
                if budget.used >= budget.max_calls:
                    aborted = True
                    stop = True
                else:
                    try:
                        judge_result = _judge(
                            judge_llm, case["question"], answer, context, budget
                        )
                    except BudgetExceeded:
                        aborted = True
                        stop = True
                    except Exception as exc:
                        judge_result = {
                            "faithful": 0,
                            "reason": f"judge error: {exc}",
                        }

        score = _score_case(case, answer, retrieved, context)
        if error:
            score.update(
                {
                    "passed": False,
                    "correct": False,
                    "refusal_ok": False,
                    "cause": "generation_error",
                }
            )

        result = {
            "id": case["id"],
            "type": case["type"],
            "question": case["question"],
            "must_refuse": case.get("must_refuse", False),
            "answer": answer,
            "retrieved": retrieved,
            "expected_sources": case.get("expect_sources") or [],
            "expect_page": case.get("expect_page"),
            "latency": latency,
            "usage": usage,
            "from_cache": from_cache,
            "judge": judge_result,
            "error": error,
            **score,
        }
        results.append(result)

        if not no_cache and not error:
            if (not from_cache) or (
                judge_result is not None
                and (not cached or cached.get("judge") is None)
            ):
                _write_cache(
                    key,
                    {
                        "question": case["question"],
                        "history": _canon_history(case.get("history")),
                        "model": COHERE_MODEL,
                        "k": k,
                        "prompt_version": prompt_version,
                        "index_fingerprint": fingerprint,
                        "answer": answer,
                        "usage": usage,
                        "latency": latency,
                        "judge": judge_result,
                        "created_at": datetime.now().isoformat(timespec="seconds"),
                    },
                )

    evaluated = [
        r for r in results if not r.get("skipped") and not r.get("not_run")
    ]
    non_oos = [r for r in evaluated if not r.get("must_refuse")]
    oos = [r for r in evaluated if r.get("must_refuse")]
    traps = [r for r in non_oos if r.get("type") == "trap"]
    cited = [r for r in non_oos if r.get("citation_ok") is not None]
    judged = [r for r in non_oos if r.get("judge") is not None]

    metrics = {}
    if non_oos:
        metrics["answer_accuracy"] = sum(r["passed"] for r in non_oos) / len(non_oos)
    if oos:
        metrics["refusal_accuracy"] = sum(r["passed"] for r in oos) / len(oos)
    if traps:
        metrics["trap_pass_rate"] = sum(r["passed"] for r in traps) / len(traps)
    if cited:
        metrics["citation_accuracy"] = (
            sum(1 for r in cited if r["citation_ok"]) / len(cited)
        )
    if judged:
        metrics["faithfulness"] = (
            sum(r["judge"]["faithful"] for r in judged) / len(judged)
        )
    metrics["overall_pass_rate"] = (
        sum(r["passed"] for r in evaluated) / len(evaluated) if evaluated else None
    )

    per_type = {}
    for case_type in _ordered_types(r["type"] for r in evaluated):
        rows = [r for r in evaluated if r["type"] == case_type]
        cited_rows = [r for r in rows if r.get("citation_ok") is not None]
        refusal_rows = [r for r in rows if r.get("must_refuse")]
        per_type[case_type] = {
            "evaluated": len(rows),
            "passed": sum(r["passed"] for r in rows),
            "accuracy": sum(r["passed"] for r in rows) / len(rows),
            "citation_n": len(cited_rows),
            "citation_accuracy": (
                sum(1 for r in cited_rows if r["citation_ok"]) / len(cited_rows)
                if cited_rows
                else None
            ),
            "refusal_n": len(refusal_rows),
            "refusal_accuracy": (
                sum(1 for r in refusal_rows if r["passed"]) / len(refusal_rows)
                if refusal_rows
                else None
            ),
        }

    failure_counts = Counter(
        r["cause"] for r in evaluated if not r["passed"] and r.get("cause")
    )
    latencies = [r["latency"] for r in evaluated if r.get("latency") is not None]
    tokens_in = sum(int((r.get("usage") or {}).get("input_tokens") or 0) for r in evaluated)
    tokens_out = sum(
        int((r.get("usage") or {}).get("output_tokens") or 0) for r in evaluated
    )

    return {
        "metrics": metrics,
        "per_type": per_type,
        "failure_counts": dict(failure_counts),
        "results": results,
        "failed_cases": [
            {
                "id": r["id"],
                "type": r["type"],
                "question": r["question"],
                "answer": r["answer"],
                "cause": r["cause"],
                "error": r.get("error"),
                "expected_sources": r["expected_sources"],
                "retrieved": [
                    {
                        "source": c["source"],
                        "page": c.get("page"),
                        "score": c["score"],
                        "text": c["text"][:150],
                    }
                    for c in r.get("retrieved") or []
                ],
            }
            for r in evaluated
            if not r["passed"]
        ],
        "calls_used": budget.used,
        "cache_hits": cache_hits,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "latency_p50": percentile(latencies, 0.5),
        "latency_p95": percentile(latencies, 0.95),
        "aborted": aborted,
        "not_run": sum(1 for r in results if r.get("not_run")),
    }


def baseline_path_for(dataset: Path) -> Path:
    stem = dataset.stem
    if stem == "dataset":
        return BASELINE_PATH
    suffix = stem[len("dataset_"):] if stem.startswith("dataset_") else stem
    return EVAL_DIR / f"baseline_{suffix}.json"


def load_baseline(path: Path = BASELINE_PATH) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data.get("metrics", data)


def save_baseline(metrics: dict, path: Path = BASELINE_PATH) -> None:
    existing = load_baseline(path)
    merged = dict(existing)
    for key, value in metrics.items():
        if value is not None and isinstance(value, (int, float)):
            merged[key] = value
    path.write_text(
        json.dumps(
            {
                "updated_at": datetime.now().isoformat(timespec="seconds"),
                "metrics": merged,
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def compare_baseline(current: dict, baseline: dict):
    deltas = {}
    regressions = []
    for key, value in current.items():
        if value is None or not isinstance(value, (int, float)):
            continue
        if key not in baseline or baseline[key] is None:
            continue
        delta = value - baseline[key]
        deltas[key] = delta
        if delta < -0.05 - 1e-9:
            regressions.append(key)
    return deltas, regressions


def threshold_checks(metrics: dict) -> list[dict]:
    checks = []
    for key, threshold, operator in THRESHOLDS:
        if key not in metrics or metrics[key] is None:
            continue
        value = metrics[key]
        passed = (
            value >= threshold - 1e-9
            if operator == ">="
            else abs(value - threshold) <= 1e-9
        )
        checks.append(
            {
                "metric": key,
                "value": value,
                "threshold": threshold,
                "op": operator,
                "pass": passed,
            }
        )
    return checks


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%dT%H%M%S%f")


def _fmt(value, digits=3) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _retrieval_md(retrieval: dict) -> list[str]:
    lines = ["## Retrieval", ""]
    lines.append(
        "| k | hit@k | MRR@k | page-hit@k | avg first relevant similarity | cases | page cases |"
    )
    lines.append("|---:|---:|---:|---:|---:|---:|---:|")
    for k in sorted(
        int(key.split("@")[1])
        for key in retrieval["metrics"]
        if key.startswith("hit@")
    ):
        lines.append(
            f"| {k} | {_fmt(retrieval['metrics'].get(f'hit@{k}'))} | "
            f"{_fmt(retrieval['metrics'].get(f'mrr@{k}'))} | "
            f"{_fmt(retrieval['metrics'].get(f'page_hit@{k}'))} | "
            f"{_fmt(retrieval['metrics'].get(f'first_rel_sim@{k}'))} | "
            f"{retrieval['counts'].get(f'cases@{k}', 0)} | "
            f"{retrieval['counts'].get(f'page_cases@{k}', 0)} |"
        )
    oos = retrieval["oos_top1"]
    lines.append("")
    lines.append(
        "OOS top-1 similarity: "
        f"n={oos['n']}, min={_fmt(oos['min'])}, p50={_fmt(oos['p50'])}, "
        f"max={_fmt(oos['max'])}"
    )
    per_type = retrieval.get("per_type") or {}
    if per_type:
        lines.append("")
        lines.append("### Retrieval per type (k=4)")
        lines.append("")
        lines.append(
            "| type | n | hit@1 | hit@3 | hit@4 | hit@6 | MRR@4 | page-hit@4 | page cases |"
        )
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
        for case_type in _ordered_types(per_type):
            row = per_type[case_type]
            metrics = row["metrics"]
            counts = row["counts"]
            lines.append(
                f"| {case_type} | {counts.get('cases@4', 0)} | "
                f"{_fmt(metrics.get('hit@1'))} | {_fmt(metrics.get('hit@3'))} | "
                f"{_fmt(metrics.get('hit@4'))} | {_fmt(metrics.get('hit@6'))} | "
                f"{_fmt(metrics.get('mrr@4'))} | "
                f"{_fmt(metrics.get('page_hit@4'))} | "
                f"{counts.get('page_cases@4', 0)} |"
            )
    if retrieval.get("skipped"):
        lines.append("")
        lines.append(
            "Skipped: "
            + ", ".join(f"{s['id']} ({s['reason']})" for s in retrieval["skipped"])
        )
    return lines


def _answer_md(answer: dict) -> list[str]:
    lines = ["## Answer", ""]
    if answer.get("aborted"):
        lines.append("**Run aborted at the LLM call budget.**")
        lines.append("")
    lines.append("| metric | value |")
    lines.append("|---|---:|")
    for key, value in answer["metrics"].items():
        lines.append(f"| {key} | {_fmt(value)} |")
    lines.append("")
    lines.append(
        f"LLM calls used: **{answer['calls_used']}** · cache hits: "
        f"**{answer['cache_hits']}** · not run: **{answer['not_run']}**"
    )
    lines.append(
        f"Latency p50: {_fmt(answer['latency_p50'])}s · p95: "
        f"{_fmt(answer['latency_p95'])}s · tokens: {answer['tokens_in']} in / "
        f"{answer['tokens_out']} out"
    )
    lines.append("")
    lines.append("### Per type")
    lines.append("")
    lines.append("| type | n | accuracy | citation | refusal |")
    lines.append("|---|---:|---:|---:|---:|")
    for case_type, row in answer["per_type"].items():
        lines.append(
            f"| {case_type} | {row['evaluated']} | {_fmt(row['accuracy'])} | "
            f"{_fmt(row.get('citation_accuracy'))} | "
            f"{_fmt(row.get('refusal_accuracy'))} |"
        )
    lines.append("")
    lines.append("### Failure taxonomy")
    lines.append("")
    if answer["failure_counts"]:
        for cause, count in sorted(answer["failure_counts"].items()):
            lines.append(f"- `{cause}`: {count}")
    else:
        lines.append("No failures.")
    lines.append("")
    lines.append("### Failed cases")
    lines.append("")
    if not answer["failed_cases"]:
        lines.append("No failed cases.")
    for failed in answer["failed_cases"]:
        lines.append(f"#### {failed['id']} ({failed['type']})")
        lines.append("")
        lines.append(f"**Question:** {failed['question']}")
        lines.append(f"**Cause:** `{failed['cause']}`")
        if failed.get("error"):
            lines.append(f"**Error:** `{failed['error']}`")
        lines.append("")
        lines.append(f"**Answer:** {failed['answer'] or '(empty)'}")
        lines.append("")
        sources = ", ".join(failed["expected_sources"]) or "—"
        lines.append(f"**Expected sources:** {sources}")
        lines.append("")
        lines.append("**Retrieved chunks:**")
        lines.append("")
        for index, chunk in enumerate(failed["retrieved"], 1):
            page = chunk.get("page")
            page_text = f" p.{page}" if page is not None else ""
            text = (chunk.get("text") or "").replace("\n", " ")
            lines.append(
                f"{index}. `{chunk['source']}`{page_text} · score "
                f"{_fmt(chunk['score'])} · {text[:150]}"
            )
        lines.append("")
    return lines


def write_reports(
    stage: str,
    dataset_name: str,
    config: dict,
    cases: list[dict],
    retrieval: dict,
    answer: dict | None,
    checks: list[dict],
    deltas: dict,
    regressions: list[str],
    exit_code: int,
) -> tuple[Path, Path, Path]:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = _timestamp()
    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", dataset_name)
    md_path = REPORTS_DIR / f"{stamp}_{safe_name}.md"
    json_path = REPORTS_DIR / f"{stamp}_{safe_name}.json"
    csv_path = REPORTS_DIR / f"{stamp}_{safe_name}.csv"

    metrics = {}
    if retrieval:
        metrics.update({k: v for k, v in retrieval["metrics"].items() if v is not None})
    if answer:
        metrics.update({k: v for k, v in answer["metrics"].items() if v is not None})

    payload = {
        "timestamp": stamp,
        "stage": stage,
        "config": config,
        "metrics": metrics,
        "retrieval": {
            "metrics": retrieval["metrics"],
            "counts": retrieval["counts"],
            "per_type": retrieval.get("per_type") or {},
            "oos_top1": retrieval["oos_top1"],
            "skipped": retrieval["skipped"],
        }
        if retrieval
        else None,
        "answer": {
            "metrics": answer["metrics"],
            "per_type": answer["per_type"],
            "failure_counts": answer["failure_counts"],
            "failed_cases": answer["failed_cases"],
            "calls_used": answer["calls_used"],
            "cache_hits": answer["cache_hits"],
            "not_run": answer["not_run"],
            "aborted": answer["aborted"],
            "tokens_in": answer["tokens_in"],
            "tokens_out": answer["tokens_out"],
            "latency_p50": answer["latency_p50"],
            "latency_p95": answer["latency_p95"],
        }
        if answer
        else None,
        "thresholds": checks,
        "baseline_deltas": deltas,
        "regressions": regressions,
        "exit_code": exit_code,
    }
    json_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    md = [
        f"# RAG evaluation - {stage}",
        "",
        f"Timestamp: `{stamp}`",
        "",
        "## Config",
        "",
    ]
    for key, value in config.items():
        md.append(f"- **{key}**: `{value}`")
    md.append("")
    if retrieval:
        md.extend(_retrieval_md(retrieval))
        md.append("")
    if answer:
        md.extend(_answer_md(answer))
        md.append("")
    md.append("## Thresholds")
    md.append("")
    if checks:
        md.append("| metric | value | rule | result |")
        md.append("|---|---:|---|---|")
        for check in checks:
            result = "PASS" if check["pass"] else "FAIL"
            md.append(
                f"| {check['metric']} | {_fmt(check['value'])} | "
                f"{check['op']} {check['threshold']} | {result} |"
            )
    else:
        md.append("No thresholds applicable to this stage.")
    md.append("")
    md.append("## Baseline delta")
    md.append("")
    if deltas:
        for key, delta in sorted(deltas.items()):
            md.append(f"- `{key}`: {delta:+.3f}")
    else:
        md.append("No comparable baseline metrics.")
    if regressions:
        md.append("")
        md.append("**Regressions (>0.05):** " + ", ".join(f"`{r}`" for r in regressions))
    md.append("")
    md.append(f"Exit code: **{exit_code}**")
    md_path.write_text("\n".join(md), encoding="utf-8")

    fieldnames = [
        "id",
        "type",
        "question",
        "skipped",
        "skip_reason",
        "first_relevant_rank",
        "hit@1",
        "hit@3",
        "hit@4",
        "hit@6",
        "top1_source",
        "top1_score",
        "passed",
        "cause",
        "correct",
        "citation_ok",
        "refusal_ok",
        "answer",
        "expected_sources",
        "retrieved_sources",
        "latency_s",
        "tokens_in",
        "tokens_out",
        "from_cache",
        "judge_faithful",
    ]
    answer_by_id = {
        r["id"]: r for r in (answer or {}).get("results", []) if "id" in r
    }
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for case in cases:
            retrieval_row = retrieval["per_case"].get(case["id"], {}) if retrieval else {}
            retrieved = retrieval_row.get("retrieved") or []
            first_rank = retrieval_row.get("first_rank")
            answer_row = answer_by_id.get(case["id"], {})
            usage = answer_row.get("usage") or {}
            writer.writerow(
                {
                    "id": case["id"],
                    "type": case["type"],
                    "question": case["question"],
                    "skipped": answer_row.get("skipped", bool(retrieval_row.get("skipped"))),
                    "skip_reason": answer_row.get("skip_reason", retrieval_row.get("skipped", "")),
                    "first_relevant_rank": first_rank if first_rank is not None else "",
                    "hit@1": bool(first_rank is not None and first_rank <= 1),
                    "hit@3": bool(first_rank is not None and first_rank <= 3),
                    "hit@4": bool(first_rank is not None and first_rank <= 4),
                    "hit@6": bool(first_rank is not None and first_rank <= 6),
                    "top1_source": retrieved[0]["source"] if retrieved else "",
                    "top1_score": _fmt(retrieved[0]["score"]) if retrieved else "",
                    "passed": answer_row.get("passed", ""),
                    "cause": answer_row.get("cause", ""),
                    "correct": answer_row.get("correct", ""),
                    "citation_ok": answer_row.get("citation_ok", ""),
                    "refusal_ok": answer_row.get("refusal_ok", ""),
                    "answer": (answer_row.get("answer") or "").replace("\n", " "),
                    "expected_sources": "; ".join(case.get("expect_sources") or []),
                    "retrieved_sources": "; ".join(c["source"] for c in retrieved),
                    "latency_s": _fmt(answer_row.get("latency")),
                    "tokens_in": usage.get("input_tokens", ""),
                    "tokens_out": usage.get("output_tokens", ""),
                    "from_cache": answer_row.get("from_cache", ""),
                    "judge_faithful": (
                        answer_row.get("judge", {}).get("faithful", "")
                        if answer_row.get("judge")
                        else ""
                    ),
                }
            )
    return md_path, json_path, csv_path


def _default_max_calls() -> int:
    raw = os.getenv("LLM_CALL_LIMIT")
    if raw:
        try:
            return max(1, int(raw))
        except (TypeError, ValueError):
            pass
    return 40


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=STAGES, default="all")
    parser.add_argument("--k", type=int, default=4)
    parser.add_argument("--max-calls", type=int, default=None)
    parser.add_argument("--judge", action="store_true")
    parser.add_argument("--save-baseline", action="store_true")
    parser.add_argument("--ids", default="")
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--dataset", default=str(DATASET_PATH))
    parser.add_argument("--types", default="")
    args = parser.parse_args(argv)

    if args.k < 1:
        raise SystemExit("--k must be >= 1")
    max_calls = args.max_calls if args.max_calls is not None else _default_max_calls()

    dataset = Path(args.dataset)
    if not dataset.is_absolute():
        dataset = (Path.cwd() / dataset).resolve()
    if not dataset.is_file():
        raise SystemExit(f"Dataset not found: {dataset}")

    cases = load_dataset(dataset)
    if args.ids:
        wanted = {item.strip() for item in args.ids.split(",") if item.strip()}
        cases = [case for case in cases if case["id"] in wanted]
    if args.types:
        wanted_types = {
            item.strip() for item in args.types.split(",") if item.strip()
        }
        cases = [case for case in cases if case.get("type") in wanted_types]
    if not cases:
        raise SystemExit("No cases selected.")

    from src.chain import get_vectorstore

    store = get_vectorstore()
    fingerprint, chunk_count = index_fingerprint(store)
    if chunk_count == 0:
        raise SystemExit(
            "Vector database is empty. Ingest documents before running evaluation."
        )

    retrieval = run_retrieval(store, cases, KS)

    if args.stage in ("retrieval", "all"):
        print("Retrieval (local embeddings, no LLM calls)")
        print(
            f"{'k':>3} {'hit@k':>8} {'MRR@k':>8} {'page-hit@k':>11} "
            f"{'first_rel_sim':>14} {'cases':>6} {'pgs':>4}"
        )
        for k in sorted(
            int(key.split("@")[1])
            for key in retrieval["metrics"]
            if key.startswith("hit@")
        ):
            print(
                f"{k:>3} {_fmt(retrieval['metrics'].get(f'hit@{k}')):>8} "
                f"{_fmt(retrieval['metrics'].get(f'mrr@{k}')):>8} "
                f"{_fmt(retrieval['metrics'].get(f'page_hit@{k}')):>11} "
                f"{_fmt(retrieval['metrics'].get(f'first_rel_sim@{k}')):>14} "
                f"{retrieval['counts'].get(f'cases@{k}', 0):>6} "
                f"{retrieval['counts'].get(f'page_cases@{k}', 0):>4}"
            )
        oos = retrieval["oos_top1"]
        print(
            "OOS top-1 similarity: "
            f"n={oos['n']} min={_fmt(oos['min'])} p50={_fmt(oos['p50'])} "
            f"max={_fmt(oos['max'])}"
        )
        if retrieval.get("per_type"):
            print("\nPer type (k=4)")
            print(
                f"{'type':<12} {'n':>3} {'hit@1':>7} {'hit@3':>7} "
                f"{'hit@4':>7} {'hit@6':>7} {'MRR@4':>7} {'page@4':>7} {'pgs':>4}"
            )
            for case_type in _ordered_types(retrieval["per_type"]):
                row = retrieval["per_type"][case_type]
                metrics = row["metrics"]
                counts = row["counts"]
                print(
                    f"{case_type:<12} {counts.get('cases@4', 0):>3} "
                    f"{_fmt(metrics.get('hit@1')):>7} "
                    f"{_fmt(metrics.get('hit@3')):>7} "
                    f"{_fmt(metrics.get('hit@4')):>7} "
                    f"{_fmt(metrics.get('hit@6')):>7} "
                    f"{_fmt(metrics.get('mrr@4')):>7} "
                    f"{_fmt(metrics.get('page_hit@4')):>7} "
                    f"{counts.get('page_cases@4', 0):>4}"
                )
        if retrieval["skipped"]:
            for skipped in retrieval["skipped"]:
                print(f"SKIP {skipped['id']}: {skipped['reason']}")

    answer = None
    if args.stage in ("answer", "all"):
        answer = run_answer(
            store,
            cases,
            retrieval,
            args.k,
            max_calls,
            args.judge,
            args.no_cache,
            fingerprint,
        )
        metrics = answer["metrics"]
        print(
            "Answer: "
            f"accuracy={_fmt(metrics.get('answer_accuracy'))} "
            f"refusal={_fmt(metrics.get('refusal_accuracy'))} "
            f"trap={_fmt(metrics.get('trap_pass_rate'))} "
            f"citation={_fmt(metrics.get('citation_accuracy'))} "
            f"calls={answer['calls_used']} cache_hits={answer['cache_hits']}"
        )
        print(
            f"Latency p50={_fmt(answer['latency_p50'])}s "
            f"p95={_fmt(answer['latency_p95'])}s "
            f"tokens={answer['tokens_in']} in / {answer['tokens_out']} out"
        )
        print("\nPer type (answer)")
        print(f"{'type':<12} {'n':>3} {'accuracy':>9} {'citation':>9} {'refusal':>9}")
        for case_type, row in answer["per_type"].items():
            print(
                f"{case_type:<12} {row['evaluated']:>3} "
                f"{_fmt(row['accuracy']):>9} "
                f"{_fmt(row.get('citation_accuracy')):>9} "
                f"{_fmt(row.get('refusal_accuracy')):>9}"
            )
        if answer["aborted"]:
            print(f"Aborted at max calls ({max_calls})")
        for failed in answer["failed_cases"]:
            print(
                f"\nFAIL [{failed['id']}] ({failed['type']}) {failed['question']}"
                f"\n  cause: {failed['cause']}\n  answer: {failed['answer'][:300]}"
            )
            if failed.get("error"):
                print(f"  error: {failed['error']}")
            for index, chunk in enumerate(failed["retrieved"], 1):
                page = chunk.get("page")
                page_text = f" p.{page}" if page is not None else ""
                text = (chunk.get("text") or "").replace("\n", " ")
                print(
                    f"  [{index}] {chunk['source']}{page_text} "
                    f"score={_fmt(chunk['score'])} | {text[:150]}"
                )

    current_metrics = {}
    if retrieval:
        current_metrics.update(
            {k: v for k, v in retrieval["metrics"].items() if v is not None}
        )
    if answer:
        current_metrics.update(
            {k: v for k, v in answer["metrics"].items() if v is not None}
        )

    baseline_path = baseline_path_for(dataset)
    baseline = load_baseline(baseline_path)
    if args.ids or args.types:
        deltas, regressions = {}, []
    else:
        deltas, regressions = compare_baseline(current_metrics, baseline)
    checks = threshold_checks(current_metrics)
    failed_thresholds = [check for check in checks if not check["pass"]]
    exit_code = 1 if failed_thresholds or regressions else 0

    config = {
        "dataset": dataset.stem,
        "types": args.types or "all",
        "k": args.k,
        "max_calls": max_calls,
        "judge": args.judge,
        "no_cache": args.no_cache,
        "model": COHERE_MODEL,
        "embed_model": EMBED_MODEL,
        "index_fingerprint": fingerprint,
        "chunks": chunk_count,
        "cases": len(cases),
    }
    md_path, json_path, csv_path = write_reports(
        args.stage,
        dataset.stem,
        config,
        cases,
        retrieval,
        answer,
        checks,
        deltas,
        regressions,
        exit_code,
    )

    if args.save_baseline:
        save_baseline(current_metrics, baseline_path)
        print(f"Baseline saved: {baseline_path}")

    if deltas:
        print(
            "Baseline delta: "
            + ", ".join(f"{key} {value:+.3f}" for key, value in sorted(deltas.items()))
        )
    elif args.ids or args.types:
        print("Baseline delta: skipped for subset run.")
    else:
        print("Baseline delta: no comparable metrics.")
    if regressions:
        print("REGRESSION: " + ", ".join(regressions))
    for check in checks:
        if not check["pass"]:
            print(
                f"THRESHOLD FAIL: {check['metric']}={_fmt(check['value'])} "
                f"{check['op']} {check['threshold']}"
            )
    print(f"Report: {md_path}")
    print(f"Report: {json_path}")
    print(f"Report: {csv_path}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
