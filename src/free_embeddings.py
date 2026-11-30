from pathlib import Path

from langchain_core.embeddings import Embeddings


class FastEmbedEmbeddings(Embeddings):
    def __init__(
        self,
        model_name: str,
        cache_dir: Path | str,
        batch_size: int = 16,
        threads: int | None = None,
    ) -> None:
        from fastembed import TextEmbedding

        self.model_name = model_name
        self.batch_size = max(1, int(batch_size))
        self._model = TextEmbedding(
            model_name=model_name,
            cache_dir=str(cache_dir),
            threads=threads,
        )

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.embed(list(texts), batch_size=self.batch_size)
        return [vector.tolist() for vector in vectors]

    def embed_query(self, text: str) -> list[float]:
        vectors = self._model.embed([text], batch_size=1)
        for vector in vectors:
            return vector.tolist()
        return []
