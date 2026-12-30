"""Span-ID only retest: six frozen unseen cases, chicken anchor, and original SP-01."""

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

HOLDOUT = ROOT / "evaluation/span_retest_holdout.json"
SPAN_HOLDOUT = ROOT / "evaluation/span_holdout.json"
CAP = 10


def plan():
    unseen = read(HOLDOUT)
    check(len(unseen) == len({case["id"] for case in unseen}) == 6,
          "Expected six independent unseen cases")
    oil = next(case for case in read(SPAN_HOLDOUT) if case["id"] == "SP-01")
    cases = [*unseen, ANCHOR, oil]
    docs = {name: load(DOCS / name) for name in {case["filename"] for case in cases}}
    for case in cases:
        doc = docs[case["filename"]]
        texts = {record.page.page_number: record.page.text for record in doc.records}
        check(all(item["quote"] in texts[item["page"]] for item in case["evidence"]),
              f"Frozen source quote mismatch for {case['id']}")
        if case["expected_behavior"] == "abstain":
            check(set(case["absence_check"]["pages"]) == set(texts),
                  f"Incomplete absence check for {case['id']}")
    config = dict(
        sources={doc.filename: doc.revision for doc in docs.values()},
        digests={p.name: sha256(p.read_bytes()).hexdigest() for p in (
            HOLDOUT, SPAN_HOLDOUT, Path(__file__), ROOT / "evaluation/phase12_live.py",
            ROOT / "gemini.py")},
        model=gemini.DEFAULT, prompt=gemini.SPAN_VERSION, timeout_s=12,
        context="bounded full-document span IDs only", minimum_spacing_s=11,
        slots=len(cases), max_attempts=CAP, retry_reserve=CAP - len(cases),
    )
    return cases, docs, config


def run_one(out, number, slot, case, doc):
    file = out / f"{number:02}.json"
    row = dict(number=number, slot=slot, case_id=case["id"], state="started")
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

    with patch.dict(os.environ, ASKSARN_PUBLIC_GEMINI_SPAN_IDS="1"), \
            patch.object(gemini, "post", observe):
        result = gemini.ask(case["question"], doc, consent=True, public=True, audit=audit)
    data = dict(row, **result, **audit, **capture, state="finished")
    persist(file, data)
    print(number, slot, case["id"], result["status"], result["diagnostics"]["error"], flush=True)
    return data


def next_number(out):
    numbers = [int(path.stem) for path in out.glob("[0-9][0-9].json")]
    return max(numbers, default=0) + 1


def transient(result):
    diag = result["diagnostics"]
    status = diag.get("http_status")
    error = diag.get("error")
    if status is None:
        return error in {"timeout", "unavailable"}
    return error != "quota_exhausted" and status in {429, 500, 502, 503, 504}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--max-requests", type=int, default=0)
    args = parser.parse_args()
    cases, docs, config = plan()
    if args.out is None:
        print(json.dumps(config, ensure_ascii=False, indent=2))
        return
    check(args.max_requests == CAP, "Explicit ten-attempt budget required")
    load_local(ROOT)
    os.environ.update(ASKSARN_PUBLIC_GEMINI="1", ASKSARN_ALLOW_CLOUD="1",
                      ASKSARN_PUBLIC_GEMINI_FULL_DOCUMENT="1",
                      ASKSARN_PUBLIC_GEMINI_SPAN_IDS="1",
                      ASKSARN_PUBLIC_GEMINI_TIMEOUT="12", GEMINI_MODEL=gemini.DEFAULT)
    check(not gemini.configuration_error(public=True), "Gemini key unavailable")
    os.umask(0o077)
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    save(out / "config.json", config)
    earliest = monotonic()
    for slot, case in enumerate(cases, 1):
        while True:
            number = next_number(out)
            check(number <= CAP, "Attempt budget exhausted")
            sleep(max(0, earliest - monotonic()))
            earliest = monotonic() + config["minimum_spacing_s"]
            result = run_one(out, number, slot, case, docs[case["filename"]])
            if result["diagnostics"].get("http_status") == 200:
                break
            check(transient(result), f"Non-retryable provider outcome: {result['diagnostics']}")
            check(number < CAP, "Transient retry reserve exhausted")
            delay = result["diagnostics"].get("retry_after_s", 0)
            if delay:
                earliest = max(earliest, monotonic() + delay)


if __name__ == "__main__":
    main()
