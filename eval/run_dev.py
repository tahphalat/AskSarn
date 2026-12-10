"""Run the offline dev baseline and print a JSON report."""

import json
from pathlib import Path

from answer import Answer, answer_question
from retrieve import Evidence, PageRecord, read_pdf_records, retrieve


ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "eval" / "eval_cases.json"
PDFS = (
    ROOT / "fixtures" / "travel-policy-chat.pdf",
    ROOT / "eval" / "training.pdf",
    ROOT / "eval" / "advance.pdf",
)


def grade_case(case: dict, top: Evidence | None, result: Answer) -> dict:
    gold = case["acceptable_evidence"]
    gold_pages = {(item["source_filename"], item["page_number"]) for item in gold}
    top_hit = bool(top and (top.source_filename, top.page_number) in gold_pages)
    citation_matches = (result.source_filename, result.page_number) in gold_pages
    evidence_matches = citation_matches and any(
        (result.source_filename, result.page_number, result.quote)
        == (item["source_filename"], item["page_number"], item["evidence_quote"])
        for item in gold
    )

    if not case["answerable"]:
        outcome = "false_answer" if result.status == "answered" else "correct_abstention"
    elif result.status == "no_evidence":
        outcome = "abstention_after_hit" if top_hit else "abstention_after_miss"
    elif evidence_matches and result.quote and any(
        "".join(result.quote.split()) == "".join(expected.split())
        for expected in case["expected_answers"]
    ):
        outcome = "correct_with_valid_citation"
    else:
        # A matching page or even an exact evidence quote does not establish
        # agreement with the expected answer. Leave paraphrases to a reviewer.
        outcome = "manual_review"

    return {
        "id": case["id"],
        "question": case["question"],
        "answerable": case["answerable"],
        "top_retrieved": (
            {"source_filename": top.source_filename, "page_number": top.page_number}
            if top else None
        ),
        "top1_evidence_hit": top_hit if case["answerable"] else None,
        "status": result.status,
        "quote": result.quote,
        "citation": (
            {"source_filename": result.source_filename, "page_number": result.page_number}
            if result.source_filename is not None else None
        ),
        "gold_citation_match": citation_matches,
        "gold_evidence_match": evidence_matches,
        "outcome": outcome,
    }


def evaluate_dev(cases: list[dict], records: list[PageRecord]) -> list[dict]:
    results = []
    for case in cases:
        if case["split"] != "dev":
            continue
        question = case["question"]
        ranked = retrieve(question, records)
        answer = answer_question(question, records)
        results.append(grade_case(case, ranked[0] if ranked else None, answer))
    return results


def summarize(results: list[dict]) -> dict:
    answerable = [row for row in results if row["answerable"]]
    unanswerable = [row for row in results if not row["answerable"]]
    return {
        "top1_evidence_hits": {
            "count": sum(row["top1_evidence_hit"] for row in answerable),
            "total": len(answerable),
        },
        "confirmed_correct_with_valid_citation": {
            "count": sum(row["outcome"] == "correct_with_valid_citation" for row in answerable),
            "total": len(answerable),
        },
        "false_answers_on_unanswerable": {
            "count": sum(row["outcome"] == "false_answer" for row in unanswerable),
            "total": len(unanswerable),
        },
        "retrieval_misses": [row["id"] for row in answerable if not row["top1_evidence_hit"]],
        "abstentions_after_hit": [
            row["id"] for row in answerable if row["outcome"] == "abstention_after_hit"
        ],
        "non_gold_evidence_after_hit": [
            row["id"] for row in answerable
            if row["top1_evidence_hit"] and row["status"] == "answered"
            and not row["gold_evidence_match"]
        ],
        "manual_review": [row["id"] for row in answerable if row["outcome"] == "manual_review"],
    }


def main() -> None:
    cases = json.loads(DATASET.read_text(encoding="utf-8"))
    records = [record for path in PDFS for record in read_pdf_records(path)]
    results = evaluate_dev(cases, records)
    report = {"split": "dev", "summary": summarize(results), "cases": results}
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
