from answer import Answer
from eval import run_dev
from retrieve import Evidence


GOLD = {
    "source_filename": "policy.pdf",
    "page_number": 2,
    "evidence_quote": "Submit within 14 days.",
}
CASE = {
    "id": "dev-example",
    "split": "dev",
    "question": "How soon must I submit?",
    "answerable": True,
    "expected_answers": ["Within two weeks."],
    "acceptable_evidence": [GOLD],
}
TOP = Evidence("policy.pdf", 2, GOLD["evidence_quote"], 0.8)


def test_gold_citation_and_quote_do_not_substitute_for_factual_judgment():
    answer = Answer("answered", GOLD["evidence_quote"], "policy.pdf", 2)
    result = run_dev.grade_case(CASE, TOP, answer)
    assert result["gold_citation_match"] and result["gold_evidence_match"]
    assert result["outcome"] == "manual_review"
    assert run_dev.summarize([result])["confirmed_correct_with_valid_citation"] == {
        "count": 0, "total": 1,
    }

    exact = {**CASE, "expected_answers": [GOLD["evidence_quote"]]}
    assert run_dev.grade_case(exact, TOP, answer)["outcome"] == "correct_with_valid_citation"

    wrong_quote = Answer("answered", "Submit within 40 days.", "policy.pdf", 2)
    result = run_dev.grade_case(exact, TOP, wrong_quote)
    assert result["gold_citation_match"] and not result["gold_evidence_match"]
    assert run_dev.summarize([result])["non_gold_evidence_after_hit"] == [CASE["id"]]


def test_summary_distinguishes_miss_hit_then_abstain_and_false_answer():
    missed = run_dev.grade_case({**CASE, "id": "missed"}, None, Answer("no_evidence"))
    hit = run_dev.grade_case(CASE, TOP, Answer("no_evidence"))
    negative = {**CASE, "id": "negative", "answerable": False, "acceptable_evidence": []}
    false_answer = run_dev.grade_case(
        negative, TOP, Answer("answered", TOP.text, TOP.source_filename, TOP.page_number)
    )
    summary = run_dev.summarize([missed, hit, false_answer])
    assert summary["retrieval_misses"] == ["missed"]
    assert summary["abstentions_after_hit"] == [CASE["id"]]
    assert summary["top1_evidence_hits"] == {"count": 1, "total": 2}
    assert summary["false_answers_on_unanswerable"] == {"count": 1, "total": 1}


def test_evaluate_dev_never_passes_holdout_to_the_pipeline(monkeypatch):
    calls = []

    def retrieve(question, records):
        calls.append(("retrieve", question))
        return [TOP]

    def answer_question(question, records):
        calls.append(("answer", question))
        return Answer("no_evidence")

    monkeypatch.setattr(run_dev, "retrieve", retrieve)
    monkeypatch.setattr(run_dev, "answer_question", answer_question)
    holdout = {**CASE, "id": "holdout-example", "split": "holdout", "question": "Holdout"}
    result, = run_dev.evaluate_dev([holdout, CASE], [])
    assert result["id"] == CASE["id"]
    assert calls == [("retrieve", CASE["question"]), ("answer", CASE["question"])]
