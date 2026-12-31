"""Small, explicit catalog. Keep the indexed bytes for version-consistent links."""
from dataclasses import dataclass, field
from threading import Lock
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from ingest import read_pdf
from retrieve import PageRecord, retrieve


@dataclass
class Document:
    filename: str
    data: bytes
    revision: str
    records: list[PageRecord]
    warnings: list[str]
    page_count: int
    discovery: object = field(default=None, repr=False, compare=False)
    discovery_lock: object = field(default_factory=Lock, repr=False, compare=False)
    page_sources: str = ""


def load(path: Path) -> Document:
    data = path.read_bytes()
    return index(path.name, data, read_pdf(BytesIO(data)))


def index(filename, data, pages):
    records, warnings = [], []
    page_count = 0
    for page in pages:
        page_count += 1
        text = page.text
        if not text.strip() or "\ufffd" in text or any(
            not (c.isprintable() or c.isspace()) for c in text
        ):
            warnings.append(f"หน้า {page.page_number} ว่างหรืออ่านได้ไม่สมบูรณ์ จึงข้ามหน้านี้")
            continue
        records.append(PageRecord(filename, page))
    if not records:
        raise ValueError("No readable PDF pages")
    return Document(filename, data, sha256(data).hexdigest(), records, warnings, page_count)


def search(question, selected, prefix="/documents", *, min_score=0.25):
    # Scores depend only on the query and one page. Keep the ID beside each
    # hit across the global sort, even when two files have identical names.
    ranked = []
    warnings = []
    for key, doc in selected.items():
        warnings.extend(f"{key} · {warning}" for warning in doc.warnings)
        for hit in retrieve(question, doc.records, min_score=min_score):
            ranked.append((hit, key))
    ranked.sort(key=lambda pair: (-pair[0].score, pair[1], pair[0].page_number))
    results = []
    for hit, key in ranked[:3]:
        doc = selected[key]
        url = f"{prefix}/{key}/{doc.revision}"
        # Both bundled policies have short pages. Show the entire matching
        # page so conditions and surrounding lines stay verbatim.
        results.append(dict(document_id=key, revision=doc.revision,
                            filename=doc.filename, page=hit.page_number,
                            excerpt=hit.text, pdf=url, url=f"{url}#page={hit.page_number}"))
    return dict(status="related" if results else "no_match", results=results, warnings=warnings)
