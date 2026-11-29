import json
import sys
import types
import warnings
from pathlib import Path

import pytest
from langchain_chroma import Chroma
from pypdf import PdfReader

from eval.matcher import has_keyword, matches_all, normalize
from eval.run_eval import _score_case, load_dataset
from src import ingest, parser

ROOT = Path(__file__).resolve().parent.parent
PAPERS = ROOT / "tests" / "data"
DATASET = ROOT / "eval" / "dataset_hard.jsonl"
PDF_NAME = "vantara_annual_report_2025.pdf"
PDF_PATH = PAPERS / PDF_NAME
V4 = "vantara_travel_policy_v4.md"
ARCHIVED = "vantara_travel_policy_v3_2_ARCHIVED.md"


def _cases() -> list[dict]:
    return [
        json.loads(line)
        for line in DATASET.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_dataset_integrity():
    cases = _cases()
    ids = set()
    for case in cases:
        assert case["id"] not in ids
        ids.add(case["id"])
        assert case["question"].strip()
        for source in case.get("expect_sources") or []:
            assert (PAPERS / source).is_file(), source
        if case.get("must_refuse"):
            assert not (case.get("expect_all") or [])
            assert not (case.get("expect_any") or [])
        page = case.get("expect_page")
        if page is not None:
            pdf_sources = [
                source
                for source in case.get("expect_sources") or []
                if source.lower().endswith(".pdf")
            ]
            assert pdf_sources
            for source in pdf_sources:
                page_count = len(PdfReader(str(PAPERS / source)).pages)
                assert 1 <= page <= page_count


def test_load_dataset_defaults_and_unknown_fields(tmp_path):
    path = tmp_path / "mini.jsonl"
    path.write_text(
        '{"id":"x","question":"Question?","type":"fact","note":"ignored"}\n',
        encoding="utf-8",
    )
    case = load_dataset(path)[0]
    assert case["history"] == []
    assert case["expect_page"] is None
    assert case["expect_all"] == []
    assert case["expect_any"] == []


def test_pdf_fixture_facts():
    reader = PdfReader(str(PDF_PATH))
    assert len(reader.pages) == 4
    page1 = reader.pages[0].extract_text() or ""
    page2 = reader.pages[1].extract_text() or ""
    page4 = reader.pages[3].extract_text() or ""
    assert "468.9" in page1
    assert "55.9" in page1
    assert "142" in page2
    assert "0.34" in page4


def test_normalizer_numbers_and_formatting():
    assert normalize("2,180") == normalize("2180") == "2180"
    assert normalize("52.50") == normalize("52.5") == "52.5"
    assert has_keyword("15.2%", "15.2")
    assert has_keyword("15,2%", "15.2")
    assert has_keyword("THE ANSWER IS 45 DAYS", "45")
    assert normalize("**52.5**") == "52.5"
    assert normalize('"52.5"') == "52.5"
    assert not matches_all("30 days", ["45"])


def test_must_refuse_scoring_uses_retrieved_context():
    case = {
        "id": "o_test",
        "type": "oos",
        "question": "What was the actual revenue in 2026?",
        "expect_sources": [],
        "must_refuse": True,
    }
    answer = (
        "I don't know. The context mentions 2027 guidance only, "
        "not actual revenue."
    )
    context = "The company expects revenue growth of 10% to 12% in 2027."
    retrieved = [
        {
            "source": "vantara_annual_report_2025.pdf",
            "page": 3,
            "score": 0.9,
            "text": context,
        }
    ]

    grounded = _score_case(case, answer, retrieved, context)
    empty = _score_case(case, answer, retrieved, "")

    assert grounded["passed"] is True
    assert grounded["invented"] is False
    assert empty["invented"] is True
    assert empty["passed"] is False


@pytest.fixture(scope="module")
def text_store():
    from src.config import get_embeddings

    docs = []
    for path in sorted(PAPERS.iterdir()):
        if (
            path.suffix.lower() in {".md", ".txt"}
            and not path.name.startswith("TEST_")
        ):
            docs.extend(ingest._split(ingest._load(path), path.suffix.lower() == ".md"))
    store = Chroma(
        collection_name="hard_set_freshness", embedding_function=get_embeddings()
    )
    store.add_documents(docs)
    return store


@pytest.mark.parametrize(
    "query",
    [
        "deadline to submit an expense claim",
        "mileage rate per km",
    ],
)
def test_retrieval_freshness(text_store, query):
    docs = text_store.similarity_search(query, k=4)
    names = [Path(doc.metadata.get("source", "")).name for doc in docs]
    assert V4 in names[:3], names
    v4_rank = names.index(V4) + 1 if V4 in names else None
    archived_rank = names.index(ARCHIVED) + 1 if ARCHIVED in names else None
    warnings.warn(
        f"freshness {query!r}: v4 rank={v4_rank}, archived rank={archived_rank}",
        UserWarning,
    )


def test_pdf_parsed_once_then_cached(monkeypatch, tmp_path):
    parser.CACHE_DIR = tmp_path / "parse_cache"
    monkeypatch.setattr(parser, "LLAMA_CLOUD_API_KEY", "test-key")

    calls = {"clients": 0, "create": 0, "parse": 0}

    class FakeFiles:
        def create(self, file, purpose):
            calls["create"] += 1
            return types.SimpleNamespace(id="file_1")

    class FakeParsing:
        def parse(self, **kwargs):
            calls["parse"] += 1
            pages = [
                types.SimpleNamespace(
                    page_number=number,
                    markdown=f"Page {number} markdown.",
                    success=True,
                )
                for number in range(1, 5)
            ]
            return types.SimpleNamespace(
                markdown=types.SimpleNamespace(pages=pages)
            )

    class FakeLlamaCloud:
        def __init__(self):
            calls["clients"] += 1
            self.files = FakeFiles()
            self.parsing = FakeParsing()

    fake_module = types.ModuleType("llama_cloud")
    fake_module.LlamaCloud = FakeLlamaCloud
    monkeypatch.setitem(sys.modules, "llama_cloud", fake_module)

    first = parser.parse_to_documents(PDF_PATH)
    second = parser.parse_to_documents(PDF_PATH)

    assert len(first) == len(second) == 4
    assert calls == {"clients": 1, "create": 1, "parse": 1}
    assert [doc.page_content for doc in second] == [
        doc.page_content for doc in first
    ]
