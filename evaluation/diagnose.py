"""Read-only checks for the PR4 baseline. No changes to the ranked predictions."""
import argparse
from pathlib import Path

import answer
from evaluation.run import DATA, read
from evaluation.score import coverage
from ingest import read_pdf
from retrieve import read_pdf_records, retrieve


def recognized(question):
    compact = "".join(question.split()).rstrip("?？")
    return any(pattern.fullmatch(compact) for pattern in
               (answer._DEADLINE_QUESTION, answer._APPROVAL_QUESTION))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("evaluation/baseline"))
    run = read(parser.parse_args().out / "predictions.json")
    raw = {}
    for name in run["documents"]:
        pages = read_pdf(DATA / "pdf" / name)
        raw[name] = {str(p.page_number): p.text for p in pages}
        print(name, "nonempty", sum(bool(p.text) for p in pages), "NUL",
              sum(chr(0) in p.text for p in pages))
    gold = read(DATA / "answer_key.json")
    print("Raw spans", sum(coverage(g["evidence"], raw[g["document"]]) for g in gold))
    print("Recognized questions", sum(recognized(r["question"]) for r in run["predictions"]))
    for r in run["diagnostic"]:
        print(r["question"], "recognized", recognized(r["question"]), r.get("answer"))
        # Inspect similarities below the cutoff separately. Never feed these to the app.
        records = read_pdf_records(DATA / "pdf" / r["document"])
        print("Unfiltered similarities", [(h.page_number, h.score)
              for h in retrieve(r["question"], records, min_score=0)])
        print("Actual candidates", [(h["page_number"], h["score"]) for h in r["ranked"]])


if __name__ == "__main__":
    main()
