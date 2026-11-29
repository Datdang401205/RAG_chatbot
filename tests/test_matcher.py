from langchain_core.documents import Document

from eval.matcher import (
    has_keyword,
    invented_details,
    is_refusal,
    matches_all,
    matches_any,
    normalize,
)


def test_lowercase_and_quotes():
    assert normalize("DON\u2019T") == "do not"
    assert normalize("\u201cHello\u201d") == "hello"


def test_thousands_separator_removed():
    assert normalize("3,045 USD") == "3045 usd"
    assert normalize("3,045,000") == "3045000"


def test_decimal_trailing_zero_equivalent():
    assert normalize("79.20") == normalize("79.2") == "79.2"
    assert normalize("0.80") == "0.8"


def test_time_units_equivalent():
    assert normalize("15 min") == normalize("15 minutes") == "15 minutes"
    assert normalize("72-hour") == "72 hours"
    assert normalize("15 mins") == "15 minutes"


def test_keyword_boundaries():
    assert has_keyword("There are 28 days", "28")
    assert not has_keyword("There are 1280 days", "28")
    assert has_keyword("Starter has no API access", "no")
    assert not has_keyword("I know the answer", "no")
    assert has_keyword("People work 3 days remotely", "3")
    assert not has_keyword("Founded in 2019", "3")
    assert has_keyword("It costs 79.20 USD", "79.2")
    assert not has_keyword("It costs 179.20 USD", "79.2")
    assert has_keyword("Maya Okonkwo and Daniel Reyes.", "Reyes")
    assert has_keyword("Founded in 2019.", "2019")


def test_matches_all_and_any():
    text = "Enterprise costs 79.20 with annual billing."
    assert matches_all(text, ["Enterprise", "79.2"])
    assert not matches_all(text, ["Starter", "79.2"])
    assert matches_any(text, ["Starter", "79.2"])
    assert matches_any(text, [])


def test_refusal_markers():
    assert is_refusal("I don't know.")
    assert is_refusal("I do not know based on the context.")
    assert is_refusal("I can't answer that from the provided documents.")
    assert not is_refusal("No, Enterprise requires a demo call.")


def test_invented_details():
    assert not invented_details("I don't know.", "Who is the CTO?")
    assert invented_details("I don't know, but the CEO is Jane Doe.", "Who is the CEO?")
    assert invented_details("I don't know the salary is 500000.", "What is the CEO's salary?")
    assert not invented_details(
        "I don't know about Q4 2026.", "What was the Q4 2026 revenue?"
    )
