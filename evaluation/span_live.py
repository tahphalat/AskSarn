"""Paired live trial of literal quotes and span IDs on identical full-document pages."""

import argparse
import json
import os
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from unittest.mock import patch

import gemini
from catalog import load
from evaluation.gemini_run import load_local, persist
from evaluation.phase12_live import ANCHOR, DOCS, ROOT
from evaluation.run import check, read, save

HOLDOUT = ROOT / "evaluation/span_holdout.json"
# 22 paired slots (11 cases x 2 arms) plus 4 transient-503 retry attempts.
CAP = 26


def plan():
    holdout = read(HOLDOUT)
    check(len(holdout) == len({case["id"] for case in holdout}) == 8,
          "Expected eight independent holdout cases")
    direct = next(case for case in holdout if case["category"] == "direct")
    pairs = [ANCHOR, direct, ANCHOR, ANCHOR, *(case for case in holdout if case != direct)]
    docs = {name: load(DOCS / name) for name in {case["filename"] for case in pairs}}
    for case in pairs:
        doc = docs[case["filename"]]
        pages = {record.page.page_number: record.page.text for record in doc.records}
        check(all(span["quote"] in pages[span["page"]] for span in case["evidence"]),
              f"Frozen source quote mismatch for {case['id']}")
    config = dict(
        sources={doc.filename: doc.revision for doc in docs.values()},
        digests={p.name: sha256(p.read_bytes()).hexdigest() for p in
                 (HOLDOUT, Path(__file__), ROOT / "gemini.py", ROOT / "evaluation/phase12_live.py")},
        model=gemini.DEFAULT, prompts=[gemini.VERSION, gemini.SPAN_VERSION], timeout_s=12,
        context="bounded full-document for both arms", minimum_spacing_s=11,
        smoke_requests=4, max_attempts=CAP,
    )
    jobs = []
    for pair, case in enumerate(pairs, 1):
        arms = ("quote", "spans") if pair % 2 else ("spans", "quote")
        jobs.extend((pair, case, arm) for arm in arms)
    return jobs, docs, config


def run_one(out, number, slot, pair, case, arm, doc):
    file = out / f"{number:02}.json"
    row = dict(number=number, slot=slot, pair=pair, case_id=case["id"], arm=arm,
               state="started")
    with file.open("x", encoding="utf-8") as handle:
        json.dump(row, handle)
    post = gemini.post
    key = os.environ["GEMINI_API_KEY"].strip().encode()
    capture, audit = {}, {}

    def observe(body, **kwargs):
        capture["payload_sha256"] = sha256(json.dumps(body, ensure_ascii=False).encode()).hexdigest()
        try:
            response = post(body, **kwargs)
        except OSError as exc:
            capture["transport_exception"] = type(exc).__name__
            raise
        (out / f"{number:02}.response.bin").write_bytes(response[1].replace(key, b"[REDACTED]"))
        return response

    with patch.dict(os.environ, ASKSARN_PUBLIC_GEMINI_SPAN_IDS=str(int(arm == "spans"))), \
            patch.object(gemini, "post", observe):
        result = gemini.ask(case["question"], doc, consent=True, public=True, audit=audit)
    data = dict(row, **result, **audit, **capture, state="finished")
    persist(file, data)
    print(number, slot, case["id"], arm, result["status"], result["diagnostics"]["error"], flush=True)
    return data


def rows(out):
    return [read(path) for path in sorted(out.glob("[0-9][0-9].json"))]


def next_number(out):
    attempts = rows(out)
    return max((row["number"] for row in attempts), default=0) + 1


def run_job(out, number, slot, job, doc, earliest):
    pair, case, arm = job
    while True:
        check(number <= CAP, "Attempt budget exhausted")
        sleep(max(0, earliest - monotonic()))
        earliest = monotonic() + 11
        result = run_one(out, number, slot, pair, case, arm, doc)
        diag = result["diagnostics"]
        status = diag.get("http_status")
        if status == 503:
            number += 1
            earliest = max(earliest, monotonic() + diag.get("retry_after_s", 0))
            continue
        if status != 200:
            check(False, f"Non-retryable provider outcome: {status}")
        return number + 1, earliest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("smoke", "expand"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--max-requests", type=int, default=0)
    args = parser.parse_args()
    jobs, docs, config = plan()
    if not args.stage:
        print(json.dumps(config, ensure_ascii=False, indent=2))
        return
    check(args.out is not None and CAP <= args.max_requests <= CAP, "Explicit trial budget required")
    load_local(ROOT)
    os.environ.update(ASKSARN_PUBLIC_GEMINI="1", ASKSARN_ALLOW_CLOUD="1",
                      ASKSARN_PUBLIC_GEMINI_FULL_DOCUMENT="1", ASKSARN_PUBLIC_GEMINI_TIMEOUT="12",
                      GEMINI_MODEL=gemini.DEFAULT)
    check(not gemini.configuration_error(public=True), "Gemini key unavailable")
    os.umask(0o077)
    out = args.out
    if args.stage == "smoke":
        out.mkdir(parents=True)
        save(out / "config.json", config)
        first = 0
        end = 4
        number = 1
        earliest = monotonic()
    else:
        check(read(out / "config.json") == config, "Frozen inputs changed")
        attempts = rows(out)
        by_slot = {}
        for row in attempts:
            by_slot.setdefault(row["slot"], []).append(row)
        check(set(by_slot) == {1, 2, 3, 4} and
              all(any(row["diagnostics"].get("http_status") == 200 for row in group)
                  for group in by_slot.values()),
              "Smoke did not complete all four slots with HTTP 200")
        check(len(attempts) < CAP, "Attempt budget exhausted")
        first = 4
        end = len(jobs)
        number = next_number(out)
        earliest = monotonic() + 11
    for index in range(first, end):
        pair, case, arm = jobs[index]
        number, earliest = run_job(
            out, number, index + 1, jobs[index], docs[case["filename"]], earliest)


if __name__ == "__main__":
    main()
