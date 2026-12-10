"""Run the frozen answer pipelines once against the unseen document pair."""

import argparse
from collections import Counter
from dataclasses import asdict
from http.client import HTTPConnection
import json
from statistics import median
from subprocess import check_output
from time import perf_counter

from answer import answer_question
from eval.run_dev import ROOT, grade_case
from eval.run_ollama_dev import POLICY_SOURCES
from llm_answer import answer_with_llm
from ollama_client import OllamaClient
from retrieve import read_pdf_records, retrieve


FOLDER = ROOT / "eval" / "holdout_new"
KEY = FOLDER / "holdout_key.json"
PDFS = (FOLDER / "audio-room.pdf", FOLDER / "live-room.pdf")
OUTPUT = FOLDER / "results.json"
MODEL = "gemma3:4b"
TIMEOUT = 120


def preflight(cases, page_text):
    if (
        len(cases) != 12
        or len({case["id"] for case in cases}) != 12
        or Counter(case["answerable"] for case in cases) != {True: 7, False: 5}
    ):
        raise SystemExit("Expected 12 unique cases: 7 answerable and 5 unanswerable")
    count = 0
    for case in cases:
        labels = case["acceptable_evidence"]
        facts = case["required_facts"]
        if case["split"] != "holdout" or bool(labels) != bool(facts) or bool(facts) != case["answerable"]:
            raise SystemExit(f"{case['id']}: inconsistent split, facts, or evidence labels")
        for label in labels:
            page = (label["source_filename"], label["page_number"])
            quote = label["evidence_quote"]
            if page not in page_text or not quote or quote not in page_text[page]:
                raise SystemExit(f"{case['id']}: {quote!r} missing on {page!r}")
            count += 1
    return count


def model_metadata():
    connection = HTTPConnection("127.0.0.1", 11434, timeout=5)
    endpoints = {}
    try:
        for path in ("/api/tags", "/api/version"):
            connection.request("GET", path)
            response = connection.getresponse()
            if response.status != 200:
                raise SystemExit(f"Ollama {path}: HTTP {response.status}")
            endpoints[path] = json.loads(response.read())
    finally:
        connection.close()
    selected = next(
        (model for model in endpoints["/api/tags"]["models"] if model["name"] == MODEL),
        None,
    )
    if selected is None:
        raise SystemExit(f"{MODEL} is not installed on localhost Ollama")
    return {
        "model": MODEL,
        "digest": selected["digest"],
        "ollama_version": endpoints["/api/version"]["version"],
        "temperature": 0,
        "stream": False,
        "format": "json",
        "timeout_seconds": TIMEOUT,
    }


def collect(questions, records):
    client = OllamaClient(timeout=TIMEOUT)
    outputs = []
    for question in questions:
        start = perf_counter()
        control = answer_question(question, records)
        control_ms = (perf_counter() - start) * 1000
        start = perf_counter()
        candidates = retrieve(question, records)
        gemma = answer_with_llm(question, candidates, client, policy_sources=POLICY_SOURCES)
        gemma_ms = (perf_counter() - start) * 1000
        outputs.append((control, control_ms, gemma, gemma_ms, candidates))
    return outputs


def score(cases, outputs, page_text):
    rows = []
    for case, (control, control_ms, gemma, gemma_ms, candidates) in zip(cases, outputs, strict=True):
        top = candidates[0] if candidates else None
        # Apply the dev scorer's full-string criterion to the complete fact list.
        labels = {**case, "expected_answers": [" ".join(case["required_facts"])]}
        row = {
            "id": case["id"],
            "required_facts": case["required_facts"],
            "gold_evidence": case["acceptable_evidence"],
            "candidates": [
                {"source_filename": page.source_filename, "page_number": page.page_number,
                 "score": page.score}
                for page in candidates
            ],
        }
        for name, answer, latency in (("control", control, control_ms), ("gemma", gemma, gemma_ms)):
            if answer.status == "error":
                result = {**asdict(answer), "outcome": "error"}
            else:
                result = grade_case(labels, top, answer)
            cited_text = page_text.get((answer.source_filename, answer.page_number), "")
            row[name] = {
                **result,
                "verbatim_on_cited_page": bool(answer.quote and answer.quote in cited_text),
                "latency_ms": round(latency, 2),
            }
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight", action="store_true", help="Check labels only, without inference")
    args = parser.parse_args()
    cases = json.loads(KEY.read_bytes())
    records = [record for path in PDFS for record in read_pdf_records(path)]
    page_text = {(record.source_filename, record.page.page_number): record.page.text for record in records}
    count = preflight(cases, page_text)
    print(f"Preflight: {count} exact quotes, {len(cases)} cases (7 answerable, 5 unanswerable)")
    if args.preflight:
        return

    metadata = {
        "commit": check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "corpus": [path.relative_to(ROOT).as_posix() for path in PDFS],
        "retrieval_min_score": 0.25,
        **model_metadata(),
    }
    # Exclusive creation prevents a second inference pass over a saved holdout run.
    with OUTPUT.open("x", encoding="utf-8") as report:
        outputs = collect([case["question"] for case in cases], records)
        rows = score(cases, outputs, page_text)
        stats = {
            name: {
                "statuses": dict(Counter(row[name]["status"] for row in rows)),
                "exact_match_correct": sum(
                    row[name]["outcome"] == "correct_with_valid_citation" for row in rows
                ),
                "median_latency_ms": round(median(row[name]["latency_ms"] for row in rows), 2),
            }
            for name in ("control", "gemma")
        }
        stats["top1_gold_hits"] = sum(bool(row["control"]["top1_evidence_hit"]) for row in rows)
        json.dump({"metadata": metadata, "summary": stats, "cases": rows}, report,
                  ensure_ascii=False, indent=2)
        report.write("\n")
    print(f"Saved all case outputs to {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
