from dataclasses import asdict
import json
from pathlib import Path

import pytest
from pypdf import PdfWriter

import answer
from answer import answer_question
from eval.run_dev import DATASET, PDFS
from ingest import Page
from retrieve import Evidence, PageRecord, read_pdf_records, retrieve


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "travel-policy-chat.pdf"
DEADLINE = "กลับจากเดินทางแล้วต้องยื่นเบิกภายในกี่วัน"
APPROVAL = "ต้องขออนุมัติก่อนเดินทางหรือไม่"
PETS = "นำสัตว์เลี้ยงไปเดินทางเพื่อปฏิบัติงานได้หรือไม่"
VISA = "เดินทางไปต่างประเทศต้องขอวีซ่าที่ไหน"


def assert_abstained(result):
    assert asdict(result) == {
        "status": "no_evidence", "quote": None,
        "source_filename": None, "page_number": None,
    }


@pytest.mark.parametrize("question", [DEADLINE, "ยื่นคำขอเบิกภายในกี่วัน"])
def test_deadline_quotes_duration_and_counting_point(question):
    records = read_pdf_records(FIXTURE)
    result = answer_question(question, records)
    assert asdict(result) == {
        "status": "answered",
        "quote": "ยื่นคำขอเบิกภายใน 30 วัน นับจากวันสิ้นสุดการเดินทาง",
        "source_filename": FIXTURE.name,
        "page_number": 2,
    }
    assert result.quote in records[1].page.text


def test_approval_has_explicit_support():
    result = answer_question(APPROVAL, read_pdf_records(FIXTURE))
    assert asdict(result) == {
        "status": "answered",
        "quote": "พนักงานต้องขออนุมัติก่อนเดินทางเพื่อปฏิบัติงาน",
        "source_filename": FIXTURE.name,
        "page_number": 1,
    }


def test_dev_th01_approval_with_policy_preamble_and_timing_question():
    cases = json.loads(DATASET.read_text(encoding="utf-8"))
    case = next(case for case in cases if case["id"] == "th01" and case["split"] == "dev")
    records = [record for path in PDFS for record in read_pdf_records(path)]

    assert asdict(answer_question(case["question"], records)) == {
        "status": "answered",
        "quote": "พนักงานต้องขออนุมัติก่อนเดินทางเพื่อปฏิบัติงาน",
        "source_filename": "travel-policy-chat.pdf",
        "page_number": 1,
    }


@pytest.mark.parametrize("case_id", ["th03", "th08"])
def test_dev_approval_does_not_answer_unsupported_facts(case_id):
    cases = json.loads(DATASET.read_text(encoding="utf-8"))
    case = next(case for case in cases if case["id"] == case_id and case["split"] == "dev")
    records = [record for path in PDFS for record in read_pdf_records(path)]

    assert_abstained(answer_question(case["question"], records))


def test_approval_timing_does_not_accept_a_training_policy_preamble():
    records = [record for path in PDFS for record in read_pdf_records(path)]
    question = "ตามนโยบายการเดินทางไปอบรม พนักงานต้องขออนุมัติเมื่อไร"

    assert_abstained(answer_question(question, records))


def test_dev_th02_deadline_with_policy_preamble_and_counting_question():
    cases = json.loads(DATASET.read_text(encoding="utf-8"))
    case = next(case for case in cases if case["id"] == "th02" and case["split"] == "dev")
    records = [record for path in PDFS for record in read_pdf_records(path)]

    assert asdict(answer_question(case["question"], records)) == {
        "status": "answered",
        "quote": "ยื่นคำขอเบิกภายใน 30 วัน นับจากวันสิ้นสุดการเดินทาง",
        "source_filename": "travel-policy-chat.pdf",
        "page_number": 2,
    }


def test_deadline_preamble_does_not_accept_a_different_named_policy():
    records = [record for path in PDFS for record in read_pdf_records(path)]
    question = (
        "ตามนโยบายการเดินทางไปอบรม ต้องยื่นคำขอเบิกภายในกี่วัน นับจากวันไหน"
    )
    assert_abstained(answer_question(question, records, min_score=0))


def test_pets_abstains_despite_actual_topical_retrieval_hit():
    records = read_pdf_records(FIXTURE)
    assert retrieve(PETS, records)[0].page_number == 1
    assert_abstained(answer_question(PETS, records))


def test_visa_abstains_when_retrieval_is_empty():
    records = read_pdf_records(FIXTURE)
    assert retrieve(VISA, records) == []
    assert_abstained(answer_question(VISA, records))


@pytest.mark.parametrize("days,page", [(14, 7), (45, 11), (90, 3)])
def test_synthetic_deadline_is_not_hardcoded(days, page):
    quote = f"ยื่นคำขอเบิกภายใน {days} วัน นับจากวันสิ้นสุดการเดินทาง"
    records = [PageRecord("another-policy.pdf", Page(page, quote))]
    result = answer_question(DEADLINE, iter(records))
    assert (result.status, result.quote, result.source_filename, result.page_number) == (
        "answered", quote, "another-policy.pdf", page,
    )


def test_skips_high_scoring_non_evidence_and_uses_lower_candidate(monkeypatch):
    quote = "ยื่นคำขอเบิกภายใน 17 วัน นับจากวันเดินทางกลับ"
    records = [PageRecord("input.pdf", Page(1, "input"))]
    calls = []

    def fake_retrieve(question, passed_records, *, min_score):
        calls.append((question, passed_records, min_score))
        return [
            Evidence("topical.pdf", 1, "การเบิกค่าเดินทาง", 0.99),
            Evidence("support.pdf", 8, quote, 0.3),
        ]

    monkeypatch.setattr(answer, "retrieve", fake_retrieve)
    result = answer_question(DEADLINE, records)
    assert calls == [(DEADLINE, records, 0.25)]
    assert (result.quote, result.source_filename, result.page_number) == (
        quote, "support.pdf", 8,
    )


@pytest.mark.parametrize("question,text", [
    (DEADLINE, "การเบิกค่าเดินทาง ภายใน 30 วัน"),
    (DEADLINE, "ยื่นคำขอเบิกภายใน 30 วัน"),
    (DEADLINE, "ยื่นคำขอเบิกภายใน 30 วัน นับจากวันอนุมัติ"),
    (DEADLINE, "ไม่ต้องยื่นคำขอเบิกภายใน 30 วัน นับจากวันสิ้นสุดการเดินทาง"),
    (DEADLINE, "ยื่นคำขอเบิกภายใน 30 วัน นับจากวันสิ้นสุดการเดินทางหรือไม่"),
    (DEADLINE, "ยื่นคำขอเบิกภายใน 30 วัน\nนับจากวันสิ้นสุดการเดินทางเฉพาะกรณีฉุกเฉิน"),
    (APPROVAL, "การอนุมัติการเดินทาง"),
    (APPROVAL, "พนักงานไม่ต้องขออนุมัติก่อนเดินทาง"),
    (APPROVAL, "หากเดินทางต่างประเทศ พนักงานต้องขออนุมัติก่อนเดินทาง"),
    (APPROVAL, "พนักงานต้องขออนุมัติก่อนเดินทางหรือไม่"),
    (APPROVAL, "พนักงานต้องขออนุมัติหลังเดินทาง"),
    (APPROVAL, "พนักงานต้องขออนุมัติก่อนเดินทางพร้อมสัตว์เลี้ยง"),
])
def test_incomplete_or_non_declarative_evidence_abstains(question, text):
    records = [PageRecord("unsupported.pdf", Page(5, text))]
    assert retrieve(question, records, min_score=0)
    assert_abstained(answer_question(question, records, min_score=0))


@pytest.mark.parametrize("question", [
    "นำสัตว์เลี้ยงไปด้วยต้องขออนุมัติก่อนเดินทางหรือไม่",
    "ต้องขออนุมัติก่อนเดินทางหรือไม่ และนำสัตว์เลี้ยงไปได้ไหม",
    "ต้องขออนุมัติก่อนเดินทางพร้อมสัตว์เลี้ยงไหม",
    "ค่าที่พักยื่นคำขอเบิกภายในกี่วัน",
    "", "   ",
])
def test_unsupported_or_compound_question_is_not_partially_answered(question):
    assert_abstained(answer_question(question, read_pdf_records(FIXTURE), min_score=0))


def test_wrapped_quote_preserves_original_whitespace():
    quote = "ยื่นคำขอเบิกภายใน  ๑๔ วัน\nนับจากวันสิ้นสุดการเดินทาง"
    records = [PageRecord("wrapped.pdf", Page(6, "หัวข้อ\n" + quote + "\n6 / 9"))]
    result = answer_question(DEADLINE, records, min_score=0)
    assert result.quote == quote
    assert result.quote in records[0].page.text


def test_original_pdf_page_survives_a_leading_blank_page(tmp_path):
    path = tmp_path / "shifted.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.append(FIXTURE)
    writer.write(path)
    result = answer_question(DEADLINE, read_pdf_records(path))
    assert result.status == "answered"
    assert (result.source_filename, result.page_number) == (path.name, 3)


def test_empty_corpus_and_existing_retrieval_filter():
    assert_abstained(answer_question(DEADLINE, []))
    assert_abstained(answer_question(DEADLINE, read_pdf_records(FIXTURE), min_score=1))
    with pytest.raises(ValueError):
        answer_question(DEADLINE, [], min_score=2)
