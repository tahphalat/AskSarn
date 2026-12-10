import json

import pytest

from eval.run_dev import PDFS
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


def test_exact_quote_resolves_citation_from_actual_retrieval():
    records = [record for path in PDFS for record in read_pdf_records(path)]
    candidates = retrieve(QUESTION, records)
    index, page = next(
        (index, page) for index, page in enumerate(candidates, 1)
        if (page.source_filename, page.page_number) == ("training.pdf", 2)
    )
    client = FakeClient(proposal(f"c{index}", TRAINING_QUOTE), {"verdict": "supported"})

    result = answer_with_llm(QUESTION, candidates, client)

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


@pytest.mark.parametrize("output", [
    proposal("c9", TRAINING_QUOTE),
    proposal("c2", "ขอเบิกภายใน 99 วัน"),
    proposal("c2", WORK_QUOTE),
    {**proposal("c2", TRAINING_QUOTE), "page_number": 99},
    '{"status":',
])
def test_rejects_invalid_proposals_before_support_check(output):
    client = FakeClient(output)

    assert answer_with_llm(QUESTION, [WORK, TRAINING], client) == LLMAnswer(
        "error", error="invalid_model_output",
    )
    assert len(client.calls) == 1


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
