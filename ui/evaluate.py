import csv
import io
import re
import time

import streamlit as st

from src import db
from src.config import TEST_DATA_DIR
from ui import common

BUILTIN_CASES = [
    {
        "question": "Who is the CISO?",
        "keywords": ["Tomas", "Lindqvist"],
        "source": "security_policy.txt",
        "dont_know": False,
    },
    {
        "question": "How many days of annual leave do employees get?",
        "keywords": ["28"],
        "source": "company_handbook.md",
        "dont_know": False,
    },
    {
        "question": "What is the price of the Growth plan?",
        "keywords": ["49"],
        "source": "product_faq.md",
        "dont_know": False,
    },
    {
        "question": "How long are server logs retained?",
        "keywords": ["90"],
        "source": "security_policy.txt",
        "dont_know": False,
    },
    {
        "question": "What is the API rate limit for Enterprise?",
        "keywords": ["600"],
        "source": "product_faq.md",
        "dont_know": False,
    },
    {
        "question": "What uptime does Enterprise SLA guarantee?",
        "keywords": ["99.95", "10"],
        "source": "product_faq.md",
        "dont_know": False,
    },
    {
        "question": "Which plan do I need to use the Pilot AI assistant?",
        "keywords": ["Enterprise"],
        "source": "product_faq.md",
        "dont_know": False,
    },
    {
        "question": "How fast must the team respond to a SEV-1 incident?",
        "keywords": ["15", "72"],
        "source": "security_policy.txt",
        "dont_know": False,
    },
    {
        "question": "Who is the CTO of Zentora Labs?",
        "keywords": [],
        "source": "",
        "dont_know": True,
    },
    {
        "question": "What is the capital of France?",
        "keywords": [],
        "source": "",
        "dont_know": True,
    },
    {
        "question": "What is the CEO's salary?",
        "keywords": [],
        "source": "",
        "dont_know": True,
    },
]

STOPWORDS = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "for",
    "of",
    "to",
    "in",
    "on",
    "at",
    "by",
    "from",
    "with",
    "is",
    "are",
    "was",
    "were",
    "be",
    "no",
    "yes",
    "not",
    "only",
    "all",
    "per",
    "within",
    "after",
    "before",
    "customers",
    "customer",
    "employees",
    "employee",
    "users",
    "user",
}


def _extract_keywords(expected: str) -> list[str]:
    keywords: list[str] = []
    for match in re.finditer(r"\d+(?:[.,]\d+)?", expected):
        token = match.group(0)
        if token not in keywords:
            keywords.append(token)
    proper = r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\b|\b[A-Z]{2,}\b"
    for match in re.finditer(proper, expected):
        token = match.group(0).strip()
        if token.lower() in STOPWORDS:
            continue
        if token not in keywords:
            keywords.append(token)
    if not keywords:
        for word in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", expected):
            if word.lower() in STOPWORDS:
                continue
            if word not in keywords:
                keywords.append(word)
            if len(keywords) >= 2:
                break
    return keywords[:4]


def _parse_markdown(text: str) -> list[dict]:
    cases = []
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            section = stripped[3:].strip()
            continue
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 3:
            continue
        if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells):
            continue
        if cells[0].lower() == "#" or cells[1].lower() == "question":
            continue
        question = cells[1]
        expected = cells[2]
        if not question or question.startswith("#"):
            continue
        source = ""
        if len(cells) >= 4:
            match = re.search(
                r"[\w\-]+\.(?:md|txt|pdf|docx|pptx|xlsx)", cells[3], re.I
            )
            source = match.group(0) if match else ""
        lowered = section.lower()
        dont_know = (
            section.upper().startswith("E")
            or "out-of-scope" in lowered
            or "i don't know" in expected.lower()
            or "i do not know" in expected.lower()
        )
        cases.append(
            {
                "question": question,
                "keywords": [] if dont_know else _extract_keywords(expected),
                "source": source,
                "dont_know": dont_know,
            }
        )
    return cases


def _load_cases():
    path = TEST_DATA_DIR / "TEST_QUESTIONS.md"
    if path.exists():
        try:
            cases = _parse_markdown(path.read_text(encoding="utf-8"))
            if cases:
                return cases, "TEST_QUESTIONS.md"
        except Exception:
            pass
    return BUILTIN_CASES, "built-in list"


def _grade(case: dict, answer: str, sources: list[dict]):
    text = (answer or "").lower()
    if case["dont_know"]:
        passed = any(marker in text for marker in common.DONT_KNOW_MARKERS)
        return passed, "refused as expected" if passed else "did not refuse"
    missing = [
        keyword for keyword in case["keywords"] if keyword.lower() not in text
    ]
    expected_source = case.get("source") or ""
    source_ok = True
    if expected_source:
        source_ok = expected_source.lower() in text or any(
            expected_source.lower() == source["name"].lower()
            for source in sources
        )
    reasons = []
    if missing:
        reasons.append("missing: " + ", ".join(missing))
    if not source_ok:
        reasons.append("source not cited: " + expected_source)
    return (not missing and source_ok), "; ".join(reasons) or "matched"


@st.dialog("Run evaluation")
def _confirm_run(cases: list[dict]) -> None:
    limit = common.call_limit()
    current = st.session_state.llm_calls
    st.write(f"This will make **{len(cases)} LLM calls**, with a 1-second pause between questions.")
    st.caption(f"Session calls so far: {current} / {limit}")
    if current + len(cases) > limit:
        st.warning("This run may exceed the configured LLM call limit.")
    if st.button("Run", type="primary"):
        st.session_state.run_eval = True
        st.rerun()
    if st.button("Cancel"):
        st.rerun()


def _run_all(store, cases: list[dict], k: int) -> None:
    try:
        answer_chain = common.get_chain()
    except Exception as exc:
        st.error(common.friendly_error(exc))
        return

    results = []
    progress = st.progress(0.0, text="Running evaluation...")
    with st.status("Running evaluation", expanded=False) as status:
        for index, case in enumerate(cases, 1):
            status.write(f"{index}/{len(cases)} · {case['question']}")
            try:
                sources, context = common.retrieve(store, case["question"], k)
                st.session_state.llm_calls += 1
                start = time.perf_counter()
                response = answer_chain.invoke(
                    {
                        "context": context,
                        "chat_history": [],
                        "question": case["question"],
                    }
                )
                latency = time.perf_counter() - start
                answer = (
                    response.content
                    if isinstance(response.content, str)
                    else str(response.content)
                )
                usage = getattr(response, "usage_metadata", {}) or {}
                st.session_state.tokens_in += int(usage.get("input_tokens") or 0)
                st.session_state.tokens_out += int(usage.get("output_tokens") or 0)
                passed, reason = _grade(case, answer, sources)
            except Exception as exc:
                answer = ""
                sources = []
                latency = 0.0
                passed = False
                reason = common.friendly_error(exc)
            results.append(
                {
                    "question": case["question"],
                    "answer": answer,
                    "sources": sources,
                    "source": case.get("source") or "",
                    "passed": passed,
                    "reason": reason,
                    "latency": latency,
                }
            )
            progress.progress(
                index / len(cases), text=f"{index}/{len(cases)} complete"
            )
            if index < len(cases):
                time.sleep(1)
        status.update(
            label=f"Evaluation complete · {sum(r['passed'] for r in results)}"
            f"/{len(results)} passed",
            state="complete",
        )
    st.session_state.eval_results = results


def _render_results() -> None:
    results = common.get_state("eval_results") or []
    if not results:
        return
    passed = sum(1 for result in results if result["passed"])
    metric, progress = st.columns([1, 3])
    metric.metric("Score", f"{passed}/{len(results)}")
    progress.progress(passed / len(results))
    rows = []
    for index, result in enumerate(results, 1):
        answer = result["answer"].replace("\n", " ")
        if len(answer) > 160:
            answer = answer[:160] + "..."
        retrieved = ", ".join(source["name"] for source in result["sources"])
        rows.append(
            {
                "#": index,
                "Question": result["question"],
                "Result": "PASS" if result["passed"] else "FAIL",
                "Reason": result["reason"],
                "Expected source": result["source"] or "—",
                "Retrieved sources": retrieved or "—",
                "Answer": answer,
            }
        )
    st.dataframe(rows, **common.DATAFRAME_STRETCH, hide_index=True)

    buffer = io.StringIO()
    fieldnames = [
        "#",
        "Question",
        "Result",
        "Reason",
        "Expected source",
        "Retrieved sources",
        "Answer",
    ]
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    for index, result in enumerate(results, 1):
        writer.writerow(
            {
                "#": index,
                "Question": result["question"],
                "Result": "PASS" if result["passed"] else "FAIL",
                "Reason": result["reason"],
                "Expected source": result["source"] or "—",
                "Retrieved sources": ", ".join(
                    source["name"] for source in result["sources"]
                )
                or "—",
                "Answer": result["answer"],
            }
        )
    st.download_button(
        "Download results (CSV)",
        buffer.getvalue().encode("utf-8"),
        file_name="evaluation_results.csv",
        mime="text/csv",
    )


def render(
    store,
    store_error: str | None,
    key_ok: bool,
    key_err: str,
    k: int,
) -> None:
    st.caption(
        "Run the test set against the current index and inspect pass/fail reasons."
    )
    if store_error:
        st.error(store_error)
        return
    if not key_ok:
        st.error(f"{key_err}. Set COHERE_API_KEY in .env to run evaluations.")
        return
    if store is None or db.stats()["ready"] == 0:
        st.warning(
            "No ready documents. Open the Documents tab to upload files or "
            "re-ingest existing ones before evaluating."
        )
        return

    cases, origin = _load_cases()
    st.caption(f"{len(cases)} cases loaded from {origin}.")
    if st.button("Run all", type="primary"):
        _confirm_run(cases)
    if common.pop_state("run_eval", False):
        _run_all(store, cases, k)
    _render_results()
