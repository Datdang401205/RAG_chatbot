"""Normalization and golden-set matching helpers (offline)."""

import re
import unicodedata

REFUSAL_MARKERS = (
    "i don't know",
    "i do not know",
    "don't know",
    "do not know",
    "not in the context",
    "not mentioned in the context",
    "is not mentioned",
    "isn't mentioned",
    "i cannot answer",
    "i can't answer",
    "unable to answer",
    "i don't have that information",
    "i do not have that information",
    "no information about",
    "not enough information",
    "i couldn't find",
    "i could not find",
    "cannot be determined",
    "not provided",
)

_COMMON_CAPITALIZED = {
    "I",
    "I'm",
    "I've",
    "The",
    "This",
    "That",
    "These",
    "Those",
    "It",
    "In",
    "On",
    "For",
    "As",
    "There",
    "Here",
    "However",
    "Based",
    "According",
    "Sorry",
    "Unfortunately",
    "Please",
    "Note",
    "No",
    "Yes",
}


def normalize(text: str) -> str:
    """Lowercase, unify quotes/separators, units, and numeric spellings."""
    text = unicodedata.normalize("NFKC", str(text or ""))
    text = (
        text.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u00a0", " ")
    )
    text = text.lower()
    text = re.sub(r"\bcan't\b", "can not", text)
    text = re.sub(r"\bwon't\b", "will not", text)
    text = re.sub(r"\bshan't\b", "shall not", text)
    text = re.sub(r"(\w+)n't\b", r"\1 not", text)
    text = re.sub(r"\bcannot\b", "can not", text)
    text = re.sub(r"\*\*|__|`", "", text)
    text = re.sub(r'(?<![a-z0-9])["\']|["\'](?![a-z0-9])', "", text)
    text = re.sub(r"(?<=\d), (?=\d{3}(?!\d))", "", text)
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    text = re.sub(r"(?<=\d),(?=\d{1,2}(?!\d))", ".", text)
    text = re.sub(r"\b(\d+)\.(\d*?[1-9])0+\b", r"\1.\2", text)
    text = re.sub(r"\b(\d+)\.0+\b", r"\1", text)
    text = re.sub(r"(?<=\d)-(?=[a-z])", " ", text)
    text = re.sub(r"\b(?:minutes?|mins?)\b", "minutes", text)
    text = re.sub(r"\b(?:hours?|hrs?)\b", "hours", text)
    text = re.sub(r"\b(?:seconds?|secs?)\b", "seconds", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def has_keyword(text: str, keyword: str) -> bool:
    """Word-boundary match for tokens/numbers, substring for phrases."""
    haystack = normalize(text)
    needle = normalize(keyword)
    if not needle:
        return True
    if re.fullmatch(r"[a-z0-9]+(?:\.[a-z0-9]+)?", needle):
        pattern = r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])"
        return re.search(pattern, haystack) is not None
    return needle in haystack


def matches_all(text: str, keywords) -> bool:
    return all(has_keyword(text, keyword) for keyword in (keywords or []))


def matches_any(text: str, keywords) -> bool:
    keywords = list(keywords or [])
    return not keywords or any(has_keyword(text, keyword) for keyword in keywords)


def is_refusal(answer: str) -> bool:
    text = normalize(answer)
    return any(normalize(marker) in text for marker in REFUSAL_MARKERS)


def _allowed_numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", normalize(text)))


def invented_details(answer: str, question: str = "", context: str = "") -> bool:
    """Detect digits/proper nouns not supported by the question or context."""
    text = normalize(answer)
    if not text:
        return False
    allowed_numbers = _allowed_numbers(question) | _allowed_numbers(context)
    for number in re.findall(r"\d+(?:\.\d+)?", text):
        if number not in allowed_numbers:
            return True

    allowed_text = normalize(question) + " " + normalize(context)
    for match in re.finditer(r"\b[A-Z][a-zA-Z'\u2019-]+\b", answer or ""):
        token = match.group(0)
        prefix = (answer or "")[: match.start()].rstrip()
        if not prefix or prefix[-1] in ".!?\n":
            continue
        if token in _COMMON_CAPITALIZED:
            continue
        if normalize(token) not in allowed_text:
            return True
    return False

