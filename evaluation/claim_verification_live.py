"""Frozen blind paired live evaluation for independent claim verification."""

import argparse
import json
import os
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep, time
from unittest.mock import patch

import gemini
from catalog import load
from evaluation.gemini_run import load_local, persist
from evaluation.phase12_live import DOCS, ROOT
from evaluation.run import check, read, save

HOLDOUT = ROOT / "evaluation/claim_verification_holdout.json"
RUBRIC = ROOT / "evaluation/claim_verification_rubric.json"
FREEZE = ROOT / "evaluation/claim_verification_freeze.json"
FIXTURES = ROOT / "evaluation/claim_verification_fixtures.json"
CAP = 48
SMOKE_SLOTS = 2
SPACING = 11


def arms_for(pair):
    return ("baseline", "claim") if pair % 2 else ("claim", "baseline")


def plan():
    cases = read(HOLDOUT)
    check(len(cases) == len({case["id"] for case in cases}) == 6,
          "Expected six independent holdout cases")
    check(sum(case["expected_behavior"] == "answer" for case in cases) == 4,
          "Expected four answerable holdout cases")
    check(sum(case["expected_behavior"] == "abstain" for case in cases) == 2,
          "Expected two abstention holdout cases")
    docs = {name: load(DOCS / name) for name in {case["filename"] for case in cases}}
    for case in cases:
        doc = docs[case["filename"]]
        texts = {record.page.page_number: record.page.text for record in doc.records}
        check(case["question"].strip(), f"Empty question for {case['id']}")
        if case["expected_behavior"] == "answer":
            check(bool(case["required_facts"]) and bool(case["evidence"]),
                  f"Missing gold facts for {case['id']}")
            check(all(item["quote"] in texts[item["page"]] for item in case["evidence"]),
                  f"Frozen source quote mismatch for {case['id']}")
            check(set(case["pages"]) == {item["page"] for item in case["evidence"]},
                  f"Gold page mismatch for {case['id']}")
        else:
            check(not case["required_facts"] and not case["evidence"] and not case["pages"],
                  f"Unexpected gold answer for {case['id']}")
            check(set(case["absence_check"]["pages"]) == set(texts),
                  f"Incomplete absence check for {case['id']}")
            for term in case["absence_check"]["terms"]:
                check(all(term not in text for text in texts.values()),
                      f"Absence term present for {case['id']}: {term}")
    files = [
        HOLDOUT, RUBRIC, FREEZE, FIXTURES,
        ROOT / "evaluation/claim_verification_live.py",
        ROOT / "gemini.py",
        ROOT / "evaluation/phase12_live.py",
        ROOT / "evaluation/gemini_run.py",
        ROOT / "evaluation/run.py",
        ROOT / "catalog.py",
    ]
    digests = {str(path.relative_to(ROOT)): sha256(path.read_bytes()).hexdigest()
               for path in files}
    jobs = []
    for pair, case in enumerate(cases, 1):
        for arm in arms_for(pair):
            jobs.append(dict(pair=pair, slot=len(jobs) + 1, case=case, arm=arm))
    config = dict(
        sources={doc.filename: doc.revision for doc in docs.values()},
        digests=digests,
        model=gemini.DEFAULT,
        prompts={"baseline": gemini.SPAN_VERSION, "claim": gemini.CLAIM_VERSION},
        timeout_s=12,
        context="bounded full-document for both arms",
        paired_cases=[case["id"] for case in cases],
        arm_order={str(job["pair"]): [item["arm"] for item in jobs
                                     if item["pair"] == job["pair"]]
                   for job in jobs[::2]},
        max_claims=gemini.MAX_CLAIMS,
        minimum_spacing_s=SPACING,
        smoke_slots=SMOKE_SLOTS,
        max_attempts=CAP,
        retry="top-level transient generator or baseline only; all attempts counted",
    )
    return jobs, docs, config


def transient(result):
    diag = result["diagnostics"]
    status = diag.get("http_status")
    error = diag.get("error")
    if status is None:
        return error in {"timeout", "unavailable"}
    return error != "quota_exhausted" and status in {408, 429, 500, 502, 503, 504}


def attempt_files(out):
    return sorted((out / "attempts").glob("[0-9][0-9].json"))


def job_files(out):
    return sorted((out / "jobs").glob("[0-9][0-9].json"))


class BudgetExhausted(Exception):
    pass


class Wire:
    def __init__(self, out, spacing):
        self.out = out
        self.dir = out / "attempts"
        self.dir.mkdir(parents=True, exist_ok=True)
        files = attempt_files(out)
        self.number = max((int(path.stem) for path in files), default=0) + 1
        called = [read(path).get("called_at", 0) for path in files]
        self.earliest = monotonic() + max(0, (max(called, default=0) + spacing - time()))
        self.spacing = spacing
        self.key = os.environ["GEMINI_API_KEY"].strip().encode()

    def next(self, meta, body, arm):
        if self.number > CAP:
            raise BudgetExhausted("48-attempt provider budget exhausted")
        number = self.number
        self.number += 1
        sleep(max(0, self.earliest - monotonic()))
        called_at = time()
        self.earliest = monotonic() + self.spacing
        required = body.get("generationConfig", {}).get(
            "responseJsonSchema", {}).get("required", [])
        kind = ("verifier" if "verdict" in required else
                "generator" if arm == "claim" else "baseline")
        payload = json.dumps(body, ensure_ascii=False).encode()
        row = dict(number=number, kind=kind, state="started",
                   payload_sha256=sha256(payload).hexdigest(), called_at=called_at, **meta)
        path = self.dir / f"{number:02}.json"
        with path.open("x", encoding="utf-8") as handle:
            json.dump(row, handle, ensure_ascii=False)
        return path, row

    def finish(self, path, row, response):
        raw = response[1].replace(self.key, b"[REDACTED]") if self.key else response[1]
        (self.dir / f"{row['number']:02}.response.bin").write_bytes(raw)
        updated = dict(row, state="finished", http_status=response[0],
                       raw_response_bytes=len(response[1]),
                       response_bytes=len(raw), finished_at=time())
        persist(path, updated)

    def fail(self, path, row, exc):
        persist(path, dict(row, state="failed", error=type(exc).__name__, finished_at=time()))


def run_one(out, wire, job, doc):
    slot, pair, case, arm = job["slot"], job["pair"], job["case"], job["arm"]
    file = out / "jobs" / f"{slot:02}.json"
    retries, all_attempts = [], []
    attempt = 0
    while True:
        attempt += 1
        calls = []
        audit = {}

        def observe(body, **kwargs):
            meta = dict(slot=slot, pair=pair, case_id=case["id"], arm=arm, try_number=attempt)
            path, row = wire.next(meta, body, arm)
            calls.append(row["number"])
            try:
                response = post(body, **kwargs)
            except OSError as exc:
                wire.fail(path, row, exc)
                raise
            wire.finish(path, row, response)
            return response

        post = gemini.post
        env = {"ASKSARN_PUBLIC_GEMINI_SPAN_IDS": "1",
               "ASKSARN_PUBLIC_GEMINI_CLAIM_VERIFICATION": str(int(arm == "claim"))}
        with patch.dict(os.environ, env), patch.object(gemini, "post", observe):
            result = gemini.ask(case["question"], doc, consent=True, public=True, audit=audit)
        all_attempts.extend(calls)
        check(result["diagnostics"]["requests"] == len(calls),
              f"Provider attempt accounting mismatch for slot {slot}")
        if result["status"] != "error" or not transient(result):
            break
        retries.append(dict(try_number=attempt, status=result["status"],
                            error=result["diagnostics"]["error"],
                            http_status=result["diagnostics"].get("http_status"),
                            attempts=calls))
        if wire.number > CAP:
            raise BudgetExhausted("48-attempt provider budget exhausted")
    data = dict(slot=slot, pair=pair, case_id=case["id"], arm=arm, state="finished",
                provider_attempts=all_attempts, retries=retries, **result, audit=audit)
    persist(file, data)
    claim_diag = result["diagnostics"].get("claim_verification", {})
    print(slot, case["id"], arm, result["status"], result["diagnostics"]["error"],
          "claims", claim_diag.get("claims"), "checked", claim_diag.get("checked"),
          "outcome", claim_diag.get("outcome"), "calls", len(all_attempts), flush=True)
    check(result["status"] != "error",
          f"Non-retryable provider outcome: {result['diagnostics']}")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("smoke", "next"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--max-requests", type=int, default=0)
    parser.add_argument("--slots", type=int, default=2)
    args = parser.parse_args()
    jobs, docs, config = plan()
    if args.stage is None:
        print(json.dumps(config, ensure_ascii=False, indent=2))
        return
    check(args.out is not None and args.max_requests == CAP,
          "Explicit 48-attempt budget required")
    load_local(ROOT)
    os.environ.update(ASKSARN_PUBLIC_GEMINI="1", ASKSARN_ALLOW_CLOUD="1",
                      ASKSARN_PUBLIC_GEMINI_FULL_DOCUMENT="1",
                      ASKSARN_PUBLIC_GEMINI_TIMEOUT="12", GEMINI_MODEL=gemini.DEFAULT)
    check(not gemini.configuration_error(public=True), "Gemini key unavailable")
    os.umask(0o077)
    out = args.out
    if args.stage == "smoke":
        check(not out.exists(), "Smoke output already exists")
        out.mkdir(parents=True)
        save(out / "config.json", config)
        selected = jobs[:SMOKE_SLOTS]
    else:
        check((out / "config.json").exists(), "Missing frozen config")
        check(read(out / "config.json") == config, "Frozen inputs changed")
        prior = [read(path) for path in job_files(out)]
        check(all(row["status"] != "error" for row in prior),
              "Prior job error requires review")
        completed = {row["slot"] for row in prior}
        pending = [job for job in jobs if job["slot"] not in completed]
        check(pending, "All paired slots complete")
        check(args.slots > 0, "Slots must be positive")
        selected = pending[:args.slots]
    (out / "jobs").mkdir(exist_ok=True)
    wire = Wire(out, config["minimum_spacing_s"])
    for job in selected:
        run_one(out, wire, job, docs[job["case"]["filename"]])


if __name__ == "__main__":
    main()
