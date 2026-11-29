from langchain_core.documents import Document

from src import ingest


def test_markdown_headers_are_preserved():
    text = "# H1\nIntro\n\n## H2\nBody\n\n### H3\nDetail"
    docs = [Document(page_content=text, metadata={"source": "doc.md"})]

    chunks = ingest._split(docs, markdown=True)

    assert chunks
    assert any(chunk.metadata.get("h1") == "H1" for chunk in chunks)
    assert any(chunk.metadata.get("h2") == "H2" for chunk in chunks)
    assert any(chunk.metadata.get("h3") == "H3" for chunk in chunks)
    assert all(chunk.metadata.get("source") == "doc.md" for chunk in chunks)


def test_chunk_size_and_overlap_are_respected(monkeypatch):
    monkeypatch.setattr(ingest, "CHUNK_SIZE", 50)
    monkeypatch.setattr(ingest, "CHUNK_OVERLAP", 10)
    text = "abcdefghij" * 20
    docs = [Document(page_content=text, metadata={"source": "long.txt"})]

    chunks = ingest._split(docs, markdown=False)

    assert len(chunks) > 1
    assert all(len(chunk.page_content) <= 50 for chunk in chunks)
    assert chunks[1].page_content[:10] == chunks[0].page_content[-10:]
