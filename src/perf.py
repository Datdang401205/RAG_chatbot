import os
import time
from contextlib import contextmanager

_KEY = "_perf_runs"
_FALLBACK: list[dict] = []


def enabled() -> bool:
    return os.getenv("APP_DEBUG", "") == "1"


def _runs() -> list[dict]:
    try:
        import streamlit as st

        state = st.session_state
    except Exception:
        return _FALLBACK
    if _KEY not in state:
        state[_KEY] = []
    return state[_KEY]


def start_run(label: str) -> None:
    if not enabled():
        return
    runs = _runs()
    runs.append({"label": label, "spans": []})
    if len(runs) > 6:
        del runs[0]


def mark(name: str, ms: float, detail: str = "") -> None:
    if not enabled():
        return
    record = {"span": name, "ms": round(ms, 2), "detail": detail}
    runs = _runs()
    if runs:
        runs[-1]["spans"].append(record)
    else:
        _FALLBACK.append(record)
    print(f"[perf] {name}: {ms:.1f} ms {detail}".rstrip())


@contextmanager
def span(name: str, detail: str = ""):
    start = time.perf_counter()
    try:
        yield
    finally:
        mark(name, (time.perf_counter() - start) * 1000, detail)


def rows(label: str | None = None) -> list[dict]:
    runs = _runs()
    if not runs:
        return []
    run = next((r for r in reversed(runs) if r["label"] == label), runs[-1]) if label else runs[-1]
    return run["spans"]


def table(records: list[dict]) -> str:
    lines = [f"| {'span':<28} | {'ms':>9} | detail", f"| {'-' * 28} | {'-' * 9} | {'-' * 20}"]
    for record in records:
        lines.append(
            f"| {record['span'][:28]:<28} | {record['ms']:>9.2f} | {record.get('detail', '')}"
        )
    return "\n".join(lines)


def render() -> None:
    import streamlit as st

    current = rows()
    if not current:
        st.caption("No spans recorded yet.")
        return
    st.caption(f"Run {len(_runs())} · {_runs()[-1]['label']}")
    st.dataframe(current, hide_index=True)
    print(table(current))
