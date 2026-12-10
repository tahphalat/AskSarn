from pathlib import Path

import pytest
from pypdf import PdfWriter

from ingest import Page, read_pdf
from retrieve import PageRecord, read_pdf_records, retrieve


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "travel-policy-chat.pdf"
APPROVAL = "ต้องขออนุมัติก่อนเดินทางหรือไม่"
REIMBURSEMENT = "ยื่นคำขอเบิกภายในกี่วัน"
PARAPHRASE = "กลับจากเดินทางแล้วต้องยื่นเบิกภายในกี่วัน"
VISA = "เดินทางไปต่างประเทศต้องขอวีซ่าที่ไหน"


@pytest.mark.parametrize(
    ("query", "expected_page"),
    [(APPROVAL, 1), (REIMBURSEMENT, 2), (PARAPHRASE, 2)],
)
def test_travel_policy_ranking(query, expected_page):
    top = retrieve(query, read_pdf_records(FIXTURE))[0]

    assert (top.source_filename, top.page_number) == (FIXTURE.name, expected_page)
    assert top.text == read_pdf(FIXTURE)[expected_page - 1].text
    assert 0 < top.score <= 1


@pytest.mark.parametrize("query", ["สำนักงานใหญ่เปิดกี่โมง", VISA])
def test_unsupported_question_returns_no_evidence(query):
    assert retrieve(query, read_pdf_records(FIXTURE)) == []


def test_minimum_score_filters_partial_overlap():
    records = read_pdf_records(FIXTURE)

    relaxed = retrieve(VISA, records, min_score=0)
    assert 0 < relaxed[0].score < 0.25
    assert retrieve(VISA, records, min_score=relaxed[0].score) == relaxed[:1]


def test_blank_page_is_skipped_and_physical_page_number_is_retained(tmp_path):
    path = tmp_path / "leading-blank.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.append(FIXTURE)
    writer.write(path)

    records = read_pdf_records(path)
    assert [record.page.page_number for record in records] == [2, 3]

    results = retrieve(
        PARAPHRASE, [PageRecord(path.name, Page(1, " \n")), *records], min_score=0
    )
    assert all(result.page_number != 1 for result in results)
    assert (results[0].source_filename, results[0].page_number) == (path.name, 3)
    assert results[0].text == read_pdf(path)[2].text


def test_evidence_identifies_the_correct_source():
    records = [
        PageRecord("travel-approval.pdf", Page(2, "พนักงานต้องขออนุมัติก่อนเดินทาง")),
        *read_pdf_records(FIXTURE),
    ]

    top = retrieve(PARAPHRASE, records)[0]
    assert (top.source_filename, top.page_number) == (FIXTURE.name, 2)
    assert "เบิกภายใน 30 วัน" in top.text


def test_tied_results_sort_by_filename_then_page_number():
    records = [
        PageRecord("b.pdf", Page(1, REIMBURSEMENT)),
        PageRecord("a.pdf", Page(7, REIMBURSEMENT)),
        PageRecord("a.pdf", Page(3, REIMBURSEMENT)),
    ]

    results = retrieve(REIMBURSEMENT, records)
    assert [(result.source_filename, result.page_number) for result in results] == [
        ("a.pdf", 3),
        ("a.pdf", 7),
        ("b.pdf", 1),
    ]
