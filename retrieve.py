"""Rank PDF pages by character-trigram overlap."""

from collections.abc import Iterable
from dataclasses import dataclass
from math import sqrt
from pathlib import Path
from unicodedata import normalize

from ingest import Page, read_pdf


@dataclass(frozen=True)
class PageRecord:
    source_filename: str
    page: Page


@dataclass(frozen=True)
class Evidence:
    source_filename: str
    page_number: int
    text: str
    score: float


def read_pdf_records(path: str | Path) -> list[PageRecord]:
    """Attach a filename to each searchable page without changing its number."""
    path = Path(path)
    return [PageRecord(path.name, page) for page in read_pdf(path) if page.text.strip()]


def _trigrams(text: str) -> set[str]:
    compact = "".join(normalize("NFC", text).casefold().split())
    return {compact[index : index + 3] for index in range(len(compact) - 2)}


def retrieve(
    query: str, records: Iterable[PageRecord], *, min_score: float = 0.25
) -> list[Evidence]:
    """Return original evidence ranked by cosine similarity of trigram sets."""
    if not 0 <= min_score <= 1:
        raise ValueError("min_score must be between 0 and 1")

    query_trigrams = _trigrams(query)
    if not query_trigrams:
        return []

    matches = []
    for record in records:
        page_trigrams = _trigrams(record.page.text)
        shared_count = len(query_trigrams & page_trigrams)
        if not shared_count:
            continue
        score = shared_count / sqrt(len(query_trigrams) * len(page_trigrams))
        if score >= min_score:
            matches.append(
                Evidence(
                    record.source_filename,
                    record.page.page_number,
                    record.page.text,
                    score,
                )
            )

    return sorted(
        matches,
        key=lambda match: (-match.score, match.source_filename, match.page_number, match.text),
    )
