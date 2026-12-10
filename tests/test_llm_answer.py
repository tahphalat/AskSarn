import json
import sys

import pytest

from eval import run_ollama_dev
from eval.run_dev import DATASET, PDFS
from llm_answer import LLMAnswer, answer_with_llm
from retrieve import Evidence, read_pdf_records, retrieve


QUESTION = (
    "ถ้าใช้สิทธิตามนโยบายเดินทางไปอบรม มีเวลาส่งเรื่องขอค่าเดินทางคืนกี่วัน "
    "แล้วเริ่มนับจากวันไหน"
)
TRAINING_QUOTE = "ยื่นคำขอเบิกค่าเดินทางไปอบรมภายใน 15 วัน นับจากวันจบการอบรม"
WORK_QUOTE = "ยื่นคำขอเบิกภายใน 30 วัน นับจากวันสิ้นสุดการเดินทาง"
WORK = Evidence("travel-policy-chat.pdf", 2, WORK_QUOTE, 0.8)
TRAINING = Evidence("training.pdf", 2, TRAINING_QUOTE, 0.7)
COPY_QUESTION = "หนังสือรับรองการเข้าอบรมที่แนบพร้อมคำขอเบิกใช้สำเนาได้ไหม"


def proposal(candidate_id, quote):
    return {"status": "answered", "candidate_id": candidate_id, "quote": quote}


class FakeClient:
    def __init__(self, *replies):
        self.replies = iter(replies)
        self.calls = []

    def __call__(self, instruction, payload):
        self.calls.append((instruction, json.loads(payload)))
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)


def test_dev_work_travel_question_excludes_training_policy(monkeypatch, capsys):
    def choose_quote(instruction, payload):
        data = json.loads(payload)
        if "candidates" not in data:
            return '{"verdict":"supported"}'
        pages = data["candidates"]
        for filename, quote in (("training.pdf", TRAINING_QUOTE), (WORK.source_filename, WORK_QUOTE)):
            for page in pages:
                if page["source_filename"] == filename and quote in page["text"]:
                    return json.dumps(proposal(page["id"], quote))
        return '{"status":"no_evidence"}'

    monkeypatch.setattr(run_ollama_dev, "OllamaClient", lambda **kwargs: choose_quote)
    monkeypatch.setattr(sys, "argv", ["run_ollama_dev", "--case", "th02"])
    run_ollama_dev.main()
    result = json.loads(capsys.readouterr().out)

    assert ["training.pdf", 2] in result["candidate_pages"]
    assert result["gemma"]["status"] == "answered"
    assert result["gemma"]["citation"] == {"source_filename": WORK.source_filename, "page_number": 2}
    assert result["gemma"]["quote"] == WORK_QUOTE


def test_exact_quote_resolves_citation_from_actual_retrieval():
    records = [record for path in PDFS for record in read_pdf_records(path)]
    candidates = retrieve(QUESTION, records)
    index, page = next(
        (index, page) for index, page in enumerate(candidates, 1)
        if (page.source_filename, page.page_number) == ("training.pdf", 2)
    )
    client = FakeClient(proposal(f"c{index}", TRAINING_QUOTE), {"verdict": "supported"})

    result = answer_with_llm(
        QUESTION, candidates, client, policy_sources=run_ollama_dev.POLICY_SOURCES
    )

    assert result == LLMAnswer("answered", TRAINING_QUOTE, "training.pdf", 2)
    assert client.calls[0][1] == {
        "question": QUESTION,
        "candidates": [
            {"id": f"c{i}", "source_filename": candidate.source_filename, "text": candidate.text}
            for i, candidate in enumerate(candidates, 1)
        ],
    }
    assert client.calls[1][1] == {
        "question": QUESTION, "source_filename": "training.pdf",
        "page_text": page.text, "quote": TRAINING_QUOTE,
    }


def test_training_scope_rejects_an_excluded_work_travel_candidate_id():
    client = FakeClient(proposal("c1", WORK_QUOTE))
    result = answer_with_llm(
        QUESTION, [WORK, TRAINING], client, policy_sources=run_ollama_dev.POLICY_SOURCES
    )

    assert result == LLMAnswer("error", error="invalid_model_output")
    assert [item["id"] for item in client.calls[0][1]["candidates"]] == ["c2"]


def test_attachment_requirement_does_not_answer_whether_copies_are_accepted():
    records = [record for path in PDFS for record in read_pdf_records(path)]
    quote = "แนบหนังสือรับรองการเข้าอบรมพร้อมคำขอเบิก"
    candidates = retrieve(COPY_QUESTION, records)
    assert candidates[0].source_filename == "training.pdf"
    assert quote in candidates[0].text
    client = FakeClient(proposal("c1", quote), {"verdict": "supported"})

    assert answer_with_llm(COPY_QUESTION, candidates, client) == LLMAnswer("no_evidence")
    assert len(client.calls) == 1


@pytest.mark.parametrize("quote", [
    "อนุญาตให้ใช้สำเนาหนังสือรับรองการเข้าอบรมประกอบคำขอเบิกได้",
    "ห้ามใช้สำเนาหนังสือรับรองการเข้าอบรมประกอบคำขอเบิก",
    "ต้องใช้หนังสือรับรองการเข้าอบรมฉบับจริงเท่านั้น",
])
def test_copy_question_can_use_explicit_document_form_rules(quote):
    candidate = Evidence("synthetic-policy.pdf", 3, quote, 0.8)
    client = FakeClient(proposal("c1", quote), {"verdict": "supported"})

    assert answer_with_llm(COPY_QUESTION, [candidate], client) == LLMAnswer(
        "answered", quote, candidate.source_filename, candidate.page_number
    )
    assert len(client.calls) == 2
    assert "explicitly permits or forbids" in client.calls[1][0]


def test_named_policy_with_no_eligible_candidate_abstains():
    client = FakeClient()
    result = answer_with_llm(
        QUESTION, [WORK], client, policy_sources=run_ollama_dev.POLICY_SOURCES
    )

    assert result == LLMAnswer("no_evidence")
    assert client.calls == []


@pytest.mark.parametrize("question", [
    "ต้องยื่นคำขอเบิกภายในกี่วัน",
    "นโยบายการเดินทางเพื่อปฏิบัติงาน กับ นโยบายการเดินทางไปอบรม ต่างกันกี่วัน",
])
def test_scope_does_not_choose_a_policy_for_an_ambiguous_question(question):
    client = FakeClient({"status": "no_evidence"})
    answer_with_llm(
        question, [WORK, TRAINING], client, policy_sources=run_ollama_dev.POLICY_SOURCES
    )

    assert [item["id"] for item in client.calls[0][1]["candidates"]] == ["c1", "c2"]


@pytest.mark.parametrize("output", [
    proposal("c9", TRAINING_QUOTE),
    {**proposal("c2", TRAINING_QUOTE), "page_number": 99},
    '{"status":',
])
def test_rejects_invalid_proposals_before_support_check(output):
    client = FakeClient(output)

    assert answer_with_llm(QUESTION, [WORK, TRAINING], client) == LLMAnswer(
        "error", error="invalid_model_output",
    )
    assert len(client.calls) == 1


def test_dev_th11_retries_non_verbatim_quote_and_accepts_valid_abstention():
    case = next(
        case for case in json.loads(DATASET.read_text(encoding="utf-8"))
        if case["split"] == "dev" and case["id"] == "th11"
    )
    records = [record for path in PDFS for record in read_pdf_records(path)]
    candidates = retrieve(case["question"], records)
    observed_quote = "การขอเงินทดรองเดินทาง"
    assert [(page.source_filename, page.page_number) for page in candidates] == [("advance.pdf", 1)]
    assert observed_quote not in candidates[0].text
    client = FakeClient(proposal("c1", observed_quote), {"status": "no_evidence"})

    assert answer_with_llm(case["question"], candidates, client) == LLMAnswer("no_evidence")
    assert len(client.calls) == 2
    assert client.calls[0][1] == client.calls[1][1]


@pytest.mark.parametrize("quote", ["ขอเบิกภายใน 99 วัน", WORK_QUOTE])
def test_second_non_verbatim_quote_stays_an_explicit_error(quote):
    invalid = proposal("c2", quote)
    client = FakeClient(invalid, invalid)

    assert answer_with_llm(QUESTION, [WORK, TRAINING], client) == LLMAnswer(
        "error", error="invalid_model_output"
    )
    assert len(client.calls) == 2


@pytest.mark.parametrize("candidate_id,quote", [("c1", WORK_QUOTE), ("c2", "15 วัน")])
def test_rejects_exact_quote_when_verifier_flags_wrong_policy_or_partial_answer(
    candidate_id, quote
):
    client = FakeClient(proposal(candidate_id, quote), {"verdict": "unsupported"})

    assert answer_with_llm(QUESTION, [WORK, TRAINING], client) == LLMAnswer("no_evidence")
    assert len(client.calls) == 2


def test_abstention_does_not_include_a_citation_or_call_verifier():
    client = FakeClient({"status": "no_evidence"})

    assert answer_with_llm(QUESTION, [WORK], client) == LLMAnswer("no_evidence")
    assert len(client.calls) == 1


def test_empty_retrieval_skips_model():
    client = FakeClient()

    assert answer_with_llm(QUESTION, [], client) == LLMAnswer("no_evidence")
    assert client.calls == []


@pytest.mark.parametrize("replies,expected_error", [
    ((TimeoutError(),), "model_error"),
    ((proposal("c2", TRAINING_QUOTE), ConnectionError()), "model_error"),
    ((proposal("c2", TRAINING_QUOTE), {"verdict": "perhaps"}), "invalid_model_output"),
])
def test_model_and_verifier_errors_are_distinct_from_abstention(replies, expected_error):
    result = answer_with_llm(QUESTION, [WORK, TRAINING], FakeClient(*replies))

    assert result == LLMAnswer("error", error=expected_error)
