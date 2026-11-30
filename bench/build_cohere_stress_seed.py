import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from langchain_core.documents import Document
from langchain_chroma import Chroma


class FixedEmbeddings:
    def __init__(self, vector):
        self.vector = vector

    def embed_documents(self, texts):
        return [list(self.vector) for _ in texts]

    def embed_query(self, text):
        return list(self.vector)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-seed", default=str(ROOT / "bench" / "cohere-seed"))
    parser.add_argument("--out", default=str(ROOT / "bench" / "cohere-seed40"))
    parser.add_argument("--chunks", type=int, default=40)
    args = parser.parse_args()

    os.environ["DEPLOY_PROFILE"] = "free"
    os.environ["FREE_EMBED_BACKEND"] = "cohere"

    from src import config

    source_chroma = Path(args.source_seed) / "chroma"
    out = Path(args.out)
    temp_chroma = Path(tempfile.mkdtemp(prefix="cohere-seed40-")) / "chroma"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    source_store = Chroma(
        collection_name=config.COLLECTION_NAME,
        persist_directory=str(source_chroma),
        embedding_function=config.get_embeddings(),
    )
    sample = source_store.get(include=["embeddings"], limit=1)
    vectors = sample.get("embeddings")
    if vectors is None or len(vectors) == 0:
        raise SystemExit("source seed has no embeddings")
    vector = list(vectors[0])

    target_store = Chroma(
        collection_name=config.COLLECTION_NAME,
        persist_directory=str(temp_chroma),
        embedding_function=FixedEmbeddings(vector),
        collection_metadata={"embed_model": "cohere/embed-v4.0"},
    )
    documents = []
    ids = []
    for index in range(args.chunks):
        ids.append(f"synthetic-{index + 1:03d}")
        documents.append(
            Document(
                page_content=(
                    f"Synthetic benchmark chunk {index + 1}. "
                    f"The fictional code is BENCH-{index + 1:03d}. "
                    "This text exists only to measure memory under a forty-chunk workload."
                ),
                metadata={
                    "source": "bench_synthetic.md",
                    "page": 1,
                    "doc_id": "seed-benchmark",
                },
            )
        )
    target_store.add_documents(documents, ids=ids)

    for name in ("storage", "uploads", "markdown", "parse-cache"):
        source = Path(args.source_seed) / name
        if source.is_dir():
            shutil.copytree(source, out / name, dirs_exist_ok=True)
    shutil.copytree(temp_chroma, out / "chroma", dirs_exist_ok=True)
    shutil.rmtree(temp_chroma.parent, ignore_errors=True)
    print(f"chunks={args.chunks} out={out} vector_dim={len(vector)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
