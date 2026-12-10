"""Quote explicit Thai reimbursement deadlines or pre-travel approval rules."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from retrieve import PageRecord, retrieve


@dataclass(frozen=True)
class Answer:
    status: Literal["answered", "no_evidence"]
    quote: str | None = None
    source_filename: str | None = None
    page_number: int | None = None


# Whole-question matching keeps unrelated and compound requests out of scope.
_DEADLINE_QUESTION = re.compile(
    r"(?:ตามนโยบายการเดินทางเพื่อปฏิบัติงาน)?"
    r"(?:กลับจาก(?:การ)?เดินทางแล้ว)?(?:พนักงาน)?(?:ต้อง)?"
    r"ยื่น(?:คำขอ)?เบิก(?:ค่า(?:ใช้จ่ายในการเดินทาง|เดินทาง))?"
    r"ภายในกี่วัน(?:หลัง(?:กลับจาก(?:การ)?เดินทาง|สิ้นสุดการเดินทาง)|นับจากวันไหน)?"
)
_APPROVAL_QUESTION = re.compile(
    r"(?:พนักงาน)?(?:ต้อง|จำเป็นต้อง)ขออนุมัติก่อน(?:การ)?เดินทาง"
    r"(?:เพื่อปฏิบัติงาน)?(?:หรือไม่|ไหม)"
    r"|ตามนโยบายการเดินทางเพื่อปฏิบัติงาน(?:พนักงาน)?ต้องขออนุมัติเมื่อไร"
)

# Require a complete declarative line or sentence to avoid quoting a clause
# from within a longer, possibly conditional statement.
_START = r"(?:\A|(?<=[\n.!?。]))[ \t]*"
_END = r"[ \t]*[.!。]?(?=[ \t]*(?:\r?\n|\Z))"
_DEADLINE_STATEMENT = re.compile(
    _START
    + r"(?P<quote>(?:พนักงาน\s*(?:ต้อง\s*)?)?"
    r"ยื่น\s*(?:คำขอ\s*)?เบิก\s*(?:ค่า(?:ใช้จ่ายในการเดินทาง|เดินทาง)\s*)?"
    r"ภายใน\s*[0-9๐-๙]+\s*วัน\s*นับ(?:จาก|ตั้งแต่)\s*วัน\s*"
    r"(?:สิ้นสุดการเดินทาง|เดินทางกลับ|กลับจากการเดินทาง)"
    + _END + r")"
)
_APPROVAL_STATEMENT = re.compile(
    _START
    + r"(?P<quote>(?:พนักงาน\s*)?ต้อง\s*ขออนุมัติ\s*ก่อน\s*"
    r"(?:การ\s*)?เดินทาง(?:\s*เพื่อปฏิบัติงาน)?"
    + _END + r")"
)


def answer_question(
    question: str, records: Iterable[PageRecord], *, min_score: float = 0.25
) -> Answer:
    """Find explicit support in rank order, preserving the quote and PDF page.

    An abstention means supporting text was not found by this system.
    """
    candidates = retrieve(question, records, min_score=min_score)
    compact = "".join(question.split()).rstrip("?？")
    if _DEADLINE_QUESTION.fullmatch(compact):
        statement = _DEADLINE_STATEMENT
    elif _APPROVAL_QUESTION.fullmatch(compact):
        statement = _APPROVAL_STATEMENT
    else:
        return Answer("no_evidence")

    for candidate in candidates:
        match = statement.search(candidate.text)
        if match:
            return Answer(
                "answered",
                match.group("quote").strip(),
                candidate.source_filename,
                candidate.page_number,
            )
    return Answer("no_evidence")
