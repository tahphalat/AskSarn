"""Rank PDF pages by character-trigram overlap."""

import re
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


def evidence_ranges(question: str, text: str, limit: int) -> list[tuple[int, int]]:
    """Return disjoint, half-open slices on one ranked page. Never cut a row."""
    if len(text) <= limit:
        return [(0, len(text))]
    # Group small rows before scoring to bound the work on newline-heavy pages.
    block_size = min(320, max(64, limit))
    blocks = []
    for line in re.finditer(r"[^\r\n]+", text):
        start, end = line.span()
        if blocks and end - blocks[-1][0] <= block_size:
            blocks[-1] = (blocks[-1][0], end)
        else:
            blocks.append((start, end))

    query = _trigrams(question)
    scores = {}
    for i, (start, end) in enumerate(blocks):
        if end - start <= limit:
            common = query & _trigrams(text[start:end])
            if common:
                scores[i] = common

    ranges = []

    def include(i):
        if not 0 <= i < len(blocks):
            return False
        merged = []
        for a, b in sorted([*ranges, blocks[i]]):
            # Only bridge adjacent rows, retaining their actual separator.
            if merged and a <= merged[-1][1] + 2 and not text[merged[-1][1]:a].strip():
                merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
            else:
                merged.append((a, b))
        if sum(b - a for a, b in merged) > limit or len(merged) > 4:
            return False
        ranges[:] = merged
        return True

    # Prefer new query terms for multipart questions, then stronger/earlier
    # matches. Include surrounding rows for labels, conditions and exceptions.
    covered = set()
    for _ in range(3):
        if not scores:
            break
        best = max(scores, key=lambda i: (len(scores[i] - covered), len(scores[i])))
        if not include(best):
            break
        covered.update(scores.pop(best))
        for i in (best - 1, best + 1):
            if include(i) and i in scores:
                covered.update(scores.pop(i))

    # Keep as much opening context as fits, without concatenating across gaps.
    for i in range(len(blocks)):
        if not include(i):
            break
    return ranges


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
