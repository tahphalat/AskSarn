from dataclasses import dataclass
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader


@dataclass(frozen=True)
class Page:
    page_number: int
    text: str


def read_pdf(path: str | Path | BytesIO) -> list[Page]:
    """Extract text by physical PDF page, numbered from 1.

    Pages without extractable text stay in the result with empty text.
    This reader uses the PDF text layer and does not perform OCR.
    """
    source = nullcontext(path) if isinstance(path, BytesIO) else Path(path).open("rb")
    with source as pdf_file:
        reader = PdfReader(pdf_file)
        return [
            Page(page_number, page.extract_text().strip())
            for page_number, page in enumerate(reader.pages, start=1)
        ]
