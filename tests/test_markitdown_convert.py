import io
import socket

import pytest
from docx import Document as DocxDocument
from docx.shared import Inches
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches as PptxInches
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from src import config, parser, upload


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("network access attempted in an offline test")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


def _docx_payload() -> bytes:
    doc = DocxDocument()
    doc.add_heading("Alpha Report", level=1)
    table = doc.add_table(rows=2, cols=2)
    for cell, value in zip(table.rows[0].cells, ("Metric", "Value")):
        cell.text = value
    for cell, value in zip(table.rows[1].cells, ("Revenue", "468.9")):
        cell.text = value
    doc.add_paragraph("Word body text.")
    stream = io.BytesIO()
    doc.save(stream)
    return stream.getvalue()


def _xlsx_payload() -> bytes:
    book = Workbook()
    north = book.active
    north.title = "North"
    north.append(["Region", "Revenue"])
    north.append(["Benelux", "40"])
    south = book.create_sheet("South")
    south.append(["Region", "Revenue"])
    south.append(["Iberia", "12"])
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def _pptx_payload() -> bytes:
    prs = Presentation()
    first = prs.slides.add_slide(prs.slide_layouts[1])
    first.shapes.title.text = "First Slide"
    first.placeholders[1].text = "Note 142"
    second = prs.slides.add_slide(prs.slide_layouts[1])
    second.shapes.title.text = "Second Slide"
    table = second.shapes.add_table(
        2, 2, PptxInches(1), PptxInches(3), PptxInches(6), Inches(1)
    ).table
    table.cell(0, 0).text = "Trucks"
    table.cell(0, 1).text = "Count"
    table.cell(1, 0).text = "Electric"
    table.cell(1, 1).text = "142"
    stream = io.BytesIO()
    prs.save(stream)
    return stream.getvalue()


def _pdf_payload() -> bytes:
    stream = io.BytesIO()
    pdf = canvas.Canvas(stream, pagesize=letter)
    pdf.drawString(72, 720, "Page one 55.9")
    pdf.drawString(72, 700, "| Metric | Value |")
    pdf.drawString(72, 685, "| --- | --- |")
    pdf.drawString(72, 670, "| Fuel | 55.9 |")
    pdf.showPage()
    pdf.drawString(72, 720, "Page two 0.34")
    pdf.save()
    return stream.getvalue()


_FIXTURES = {
    "docx": (_docx_payload, "468.9"),
    "xlsx": (_xlsx_payload, "Benelux"),
    "pptx": (_pptx_payload, "142"),
    "pdf": (_pdf_payload, "55.9"),
}


@pytest.mark.parametrize("kind", sorted(_FIXTURES))
def test_markitdown_converts_generated_fixture(temp_storage, monkeypatch, kind):
    payload, expected = _FIXTURES[kind][0](), _FIXTURES[kind][1]
    meta = upload.validate_upload(f"sample.{kind}", payload)
    path = upload.save_upload(meta, payload)
    monkeypatch.setattr(parser, "CACHE_DIR", temp_storage / "cache")

    docs = parser.convert(path, "markitdown", source=f"sample.{kind}")

    text = "\n".join(doc.page_content for doc in docs)
    print(f"{kind}: {text[:400]!r}")
    assert docs and expected in text
    assert "| ---" in text
    assert all(doc.metadata["parser"] == "markitdown" for doc in docs)
    assert all(doc.metadata["source"] == f"sample.{kind}" for doc in docs)
    if kind == "pptx":
        assert [doc.metadata["page"] for doc in docs] == [1, 2]
    elif kind == "xlsx":
        assert [doc.metadata["page"] for doc in docs] == ["North", "South"]
    else:
        assert all(doc.metadata["page"] is None for doc in docs)
    assert (parser.cache_path(path, "markitdown")).is_file()


def test_markitdown_cache_hit_does_not_reconvert(temp_storage, monkeypatch):
    payload = _docx_payload()
    meta = upload.validate_upload("cached.docx", payload)
    path = upload.save_upload(meta, payload)
    monkeypatch.setattr(parser, "CACHE_DIR", temp_storage / "cache")

    first = parser.convert(path, "markitdown")

    class Boom:
        def __init__(self, *args, **kwargs):
            raise AssertionError("MarkItDown was called on a cache hit")

    monkeypatch.setattr(parser, "_converter", Boom)
    second = parser.convert(path, "markitdown")

    assert [doc.page_content for doc in second] == [doc.page_content for doc in first]
    assert second[0].metadata["parser"] == "markitdown"


def test_markdown_storage_uses_page_separators(tmp_path, monkeypatch):
    from langchain_core.documents import Document

    from src import markdown as markdown_helpers

    monkeypatch.setattr(config, "MARKDOWN_DIR", tmp_path / "markdown")
    docs = [
        Document(page_content="# Slide", metadata={"source": "a.pptx", "page": 1}),
        Document(page_content="Body", metadata={"source": "a.pptx", "page": 2}),
    ]

    path = parser.save_markdown("doc-1", docs)

    assert path.read_text(encoding="utf-8") == (
        "<!-- page 1 -->\n\n# Slide\n\n<!-- page 2 -->\n\nBody"
    )
    assert markdown_helpers.read_markdown("doc-1").startswith("<!-- page 1 -->")
