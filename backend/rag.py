from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage

from src import chain
from src.config import HISTORY_TURNS


def build_history(messages: list[dict], turns: int = HISTORY_TURNS) -> list:
    prior = messages[:-1] if messages and messages[-1]["role"] == "user" else messages
    history = []
    for message in prior[-turns * 2 :]:
        cls = HumanMessage if message["role"] == "user" else AIMessage
        history.append(cls(content=message["content"]))
    return history


def retrieve(store, question: str, k: int, doc_ids: list[str] | None = None):
    if doc_ids is not None:
        if len(doc_ids) == 0:
            return [], chain.format_docs([])
        results = store.similarity_search_with_score(
            question, k=k, filter={"doc_id": {"$in": list(doc_ids)}}
        )
    else:
        results = store.similarity_search_with_score(question, k=k)
    docs = [doc for doc, _ in results]
    sources = []
    for doc, distance in results:
        raw = float(distance)
        similarity = max(0.0, min(1.0, 1.0 - raw / 2.0))
        source = doc.metadata.get("source", "unknown")
        sources.append(
            {
                "name": Path(source).name,
                "source": source,
                "doc_id": doc.metadata.get("doc_id", ""),
                "page": doc.metadata.get("page"),
                "score": similarity,
                "distance": raw,
                "text": doc.page_content,
            }
        )
    return sources, chain.format_docs(docs)
