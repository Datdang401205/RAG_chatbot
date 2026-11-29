import argparse
import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["APP_DEBUG"] = "1"


def _spans(at, label):
    try:
        runs = at.session_state["_perf_runs"]
    except (KeyError, AttributeError):
        return {}
    run = next((item for item in reversed(runs) if item["label"] == label), None)
    return {item["span"]: item["ms"] for item in (run or {}).get("spans", [])}


def measure() -> dict:
    start = time.perf_counter()
    import src.chain  # noqa: F401
    import src.config  # noqa: F401
    import src.ingest  # noqa: F401
    import ui.chat  # noqa: F401
    import ui.documents  # noqa: F401
    import ui.evaluate  # noqa: F401

    import_ms = (time.perf_counter() - start) * 1000
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=180)
    start = time.perf_counter()
    at.run()
    cold_ms = (time.perf_counter() - start) * 1000
    cold_spans = _spans(at, "script")
    start = time.perf_counter()
    at.run()
    warm_ms = (time.perf_counter() - start) * 1000
    warm_spans = _spans(at, "script")
    exceptions = [str(exc.value) for exc in at.exception]
    errors = [str(element.value) for element in at.error]
    return {
        "import_ms": round(import_ms, 1),
        "cold_ms": round(import_ms + cold_ms, 1),
        "first_render_ms": round(cold_ms, 1),
        "warm_ms": round(warm_ms, 1),
        "cold": cold_spans,
        "warm": warm_spans,
        "exceptions": exceptions,
        "errors": errors,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="run")
    args = parser.parse_args()
    result = measure()
    path = ROOT / "bench" / f"perf_{args.label}.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    if result["exceptions"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
