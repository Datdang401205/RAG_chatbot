import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.run_eval import load_dataset


class Budget:
    def __init__(self, max_calls: int):
        self.max_calls = max_calls
        self.used = 0

    def spend(self) -> None:
        if self.used >= self.max_calls:
            raise RuntimeError("embedding call budget exceeded")
        self.used += 1


class CountingEmbeddings:
    def __init__(self, inner, budget: Budget, mode: str):
        self.inner = inner
        self.budget = budget
        self.mode = mode

    def embed_documents(self, texts):
        if self.mode in ("all", "documents"):
            self.budget.spend()
        return self.inner.embed_documents(texts)

    def embed_query(self, text):
        if self.mode in ("all", "query"):
            self.budget.spend()
        return self.inner.embed_query(text)


def copy_docs(source: Path, target: Path) -> list[Path]:
    target.mkdir(parents=True, exist_ok=True)
    files = []
    for path in sorted(source.iterdir()):
        suffix = path.suffix.lower()
        if (
            not path.is_file()
            or path.name.startswith("TEST_")
            or suffix not in {".md", ".txt", ".pdf"}
        ):
            continue
        destination = target / path.name
        shutil.copy2(path, destination)
        files.append(destination)
    return files


def make_embeddings(backend: str, cache_dir: Path, budget: Budget):
    if backend == "baseline":
        from langchain_huggingface import HuggingFaceEmbeddings

        inner = HuggingFaceEmbeddings(
            model_name="sentence-transformers/all-MiniLM-L6-v2",
            model_kwargs={"device": "cpu"},
            encode_kwargs={"normalize_embeddings": True},
        )
        return CountingEmbeddings(inner, budget, "none"), "all-MiniLM-L6-v2"
    if backend == "fastembed":
        from src.free_embeddings import FastEmbedEmbeddings

        model = "BAAI/bge-small-en-v1.5"
        inner = FastEmbedEmbeddings(model_name=model, cache_dir=cache_dir, batch_size=16)
        return CountingEmbeddings(inner, budget, "none"), model
    from langchain_cohere import CohereEmbeddings

    inner = CohereEmbeddings(model="embed-v4.0")
    return CountingEmbeddings(inner, budget, "all"), "embed-v4.0"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=("baseline", "fastembed", "cohere"), required=True)
    parser.add_argument("--dataset", default=str(ROOT / "eval" / "dataset.jsonl"))
    parser.add_argument("--data-dir", default=str(ROOT / "tests" / "data"))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--out-dir", default=str(ROOT / "bench" / "reports"))
    args = parser.parse_args()

    os.environ["PARSER_MODE"] = "markitdown"
    os.environ["LLAMA_CLOUD_API_KEY"] = ""
    os.environ["DISABLE_WARMUP"] = "1"
    max_calls = 2 if args.backend == "cohere" else 0
    budget = Budget(max_calls)
    work = Path(tempfile.mkdtemp(prefix=f"bench-quality-{args.backend}-"))
    data_dir = work / "data"
    persist_dir = work / "chroma"
    model_dir = work / "model-cache"
    for path in (data_dir, persist_dir, model_dir):
        path.mkdir(parents=True, exist_ok=True)

    files = copy_docs(Path(args.data_dir), data_dir)
    embeddings, model = make_embeddings(args.backend, model_dir, budget)

    from src import chain, config, ingest

    config.DATA_DIR = data_dir
    config.PERSIST_DIR = persist_dir
    ingest.DATA_DIR = data_dir
    ingest.PERSIST_DIR = persist_dir
    ingest.EMBED_MODEL = model
    ingest.get_embeddings = lambda: embeddings
    chain.PERSIST_DIR = persist_dir
    chain.EMBED_MODEL = model
    chain.get_embeddings = lambda: embeddings

    started = time.perf_counter()
    ingest.ingest(paths=files, reset=True)
    store = chain.get_vectorstore(check_embedding=False)
    cases = load_dataset(Path(args.dataset))
    available_names = {path.name for path in files}
    available = [
        case
        for case in cases
        if case.get("expect_sources")
        and all(source in available_names for source in case["expect_sources"])
    ]
    if args.limit:
        available = available[: args.limit]

    hits = 0
    missed = []
    for case in available:
        sources = {
            Path(doc.metadata.get("source", "")).name
            for doc in store.similarity_search(case["question"], k=4)
        }
        expected = set(case.get("expect_sources") or [])
        if expected & sources:
            hits += 1
        else:
            missed.append({"id": case["id"], "expected": sorted(expected), "got": sorted(sources)})

    elapsed = time.perf_counter() - started
    report = {
        "backend": args.backend,
        "embed_model": model,
        "dataset": str(args.dataset),
        "cases": len(available),
        "hit_at_4": round(hits / len(available), 4) if available else 0.0,
        "missed": missed,
        "embedding_calls": budget.used,
        "duration_s": round(elapsed, 2),
        "work_dir": str(work),
    }
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"quality-{args.backend}.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
