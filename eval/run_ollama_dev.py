"""Compare the control and local Ollama on the dev split only."""

import argparse
from dataclasses import asdict
import json
from time import perf_counter

from answer import answer_question
from eval.run_dev import DATASET, PDFS, grade_case
from llm_answer import answer_with_llm
from ollama_client import OllamaClient
from retrieve import read_pdf_records, retrieve


# Trusted titles and aliases for the bundled policies, independent of PDF text and gold data.
POLICY_SOURCES = {
    "นโยบายการเดินทางเพื่อปฏิบัติงาน": "travel-policy-chat.pdf",
    "นโยบายการเดินทางไปอบรม": "training.pdf",
    "นโยบายเดินทางไปอบรม": "training.pdf",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", help="Run just this dev case")
    parser.add_argument("--timeout", type=float, default=120, help="Ollama socket timeout in seconds")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    cases = [
        case for case in json.loads(DATASET.read_text(encoding="utf-8"))
        if case["split"] == "dev" and (args.case is None or case["id"] == args.case)
    ]
    if not cases:
        parser.error("--case must identify a dev case")

    records = [record for path in PDFS for record in read_pdf_records(path)]
    client = OllamaClient(timeout=args.timeout)
    for case in cases:
        question = case["question"]
        start = perf_counter()
        control = answer_question(question, records)
        control_ms = (perf_counter() - start) * 1000

        start = perf_counter()
        candidates = retrieve(question, records)
        result = answer_with_llm(question, candidates, client, policy_sources=POLICY_SOURCES)
        model_ms = (perf_counter() - start) * 1000
        top = candidates[0] if candidates else None
        model_grade = (
            {"outcome": "error", **asdict(result)}
            if result.status == "error"
            else grade_case(case, top, result)
        )
        print(json.dumps({
            "id": case["id"],
            "candidate_pages": [[page.source_filename, page.page_number] for page in candidates],
            "control": {**grade_case(case, top, control), "latency_ms": round(control_ms, 2)},
            "gemma": {**model_grade, "latency_ms": round(model_ms, 2)},
        }, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
