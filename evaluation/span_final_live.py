"""Final preregistered blind evaluation of grounded-spans-v6 with full-document context.

Exactly one provider request per frozen slot, no retries, hard cap 16.
Claim verification stays disabled; the model, prompt and retrieval code are unchanged.
"""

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
from evaluation.phase12_live import DOCS, ROOT
from evaluation.run import check, read, save

HOLDOUT = ROOT / "evaluation/span_final_holdout.json"
CRITERIA = ROOT / "evaluation/span_final_criteria.json"
FREEZE = ROOT / "evaluation/span_final_freeze.json"
CAP = 16
SPACING = 11


def plan():
    holdout = read(HOLDOUT)
    criteria = read(CRITERIA)
    cases = holdout["cases"]
    anchor = holdout["anchor"]
    slots = holdout["slots"]
    check(holdout["frozen_before_live_calls"] is True, "Holdout is not frozen")
    check(criteria["frozen_before_live_calls"] is True, "Criteria are not frozen")
    check(len(cases) == len({case["id"] for case in cases}) == 13,
          "Expected 13 frozen cases")
    check(sum(case["expected_behavior"] == "answer" for case in cases) == 10,
          "Expected 10 fresh answerable cases")
    check(sum(case["expected_behavior"] == "abstain" for case in cases) == 3,
          "Expected 3 unanswerable cases")
    check(len(slots) == CAP, "Expected 16 frozen slots")
    check(slots.count(anchor["id"]) == 3, "Expected 3 anchor repetitions")
    by_id = {case["id"]: case for case in cases}
    by_id[anchor["id"]] = anchor
    check(set(slots) == set(by_id), "Slots must cover exactly the frozen cases")
    docs = {name: load(DOCS / name)
            for name in {case["filename"] for case in [*cases, anchor]}}
    texts = {name: {record.page.page_number: record.page.text
                    for record in doc.records} for name, doc in docs.items()}
    for name, doc in docs.items():
        full = gemini._full_document_candidates("test", doc)
        check(len(full) == len(doc.records) and not doc.warnings,
              f"Document does not qualify for bounded full-document context: {name}")
        check(sum(len(record.page.text) for record in doc.records) <= gemini.PUBLIC_CONTEXT_CHARS,
              f"Document exceeds public context budget: {name}")
    for case in [*cases, anchor]:
        doc = docs[case["filename"]]
        pages = texts[case["filename"]]
        check(case["question"].strip(), f"Empty question for {case['id']}")
        if case["expected_behavior"] == "answer":
            check(bool(case["required_facts"]) and bool(case["evidence"])
                  and bool(case["expected_answer"].strip()),
                  f"Missing gold answer for {case['id']}")
            check(all(item["quote"] in pages[item["page"]]
                      for item in case["evidence"]),
                  f"Frozen source quote mismatch for {case['id']}")
            check(set(case["pages"]) == {item["page"] for item in case["evidence"]},
                  f"Gold page mismatch for {case['id']}")
        else:
            check(not case["required_facts"] and not case["evidence"]
                  and not case["pages"] and case["expected_answer"] == "",
                  f"Unexpected gold answer for {case['id']}")
            check(set(case["absence_check"]["pages"]) == set(pages),
                  f"Incomplete absence check for {case['id']}")
            for term in case["absence_check"]["terms"]:
                check(all(term not in text for text in pages.values()),
                      f"Absence term present for {case['id']}: {term}")
    freeze = read(FREEZE)
    digests = {}
    for path, digest in freeze["files"].items():
        actual = sha256((ROOT / path).read_bytes()).hexdigest()
        check(actual == digest, f"Frozen digest mismatch: {path}")
        digests[path] = actual
    config = dict(
        sources={doc.filename: doc.revision for doc in docs.values()},
        digests=digests,
        criteria=criteria,
        slots=slots,
        cases=[case["id"] for case in cases],
        anchor=anchor["id"],
        anchor_repetitions=3,
        model=gemini.DEFAULT,
        prompt=gemini.SPAN_VERSION,
        flags=dict(ASKSARN_PUBLIC_GEMINI="1", ASKSARN_ALLOW_CLOUD="1",
                   ASKSARN_PUBLIC_GEMINI_FULL_DOCUMENT="1",
                   ASKSARN_PUBLIC_GEMINI_SPAN_IDS="1",
                   ASKSARN_PUBLIC_GEMINI_CLAIM_VERIFICATION="0"),
        timeout_s=12,
        context="bounded full-document span IDs only",
        max_attempts=CAP,
        retries_allowed=0,
        minimum_spacing_s=SPACING,
    )
    return by_id, slots, docs, config


def blind_review(out, jobs):
    rows = []
    for job in jobs:
        slot = job["slot"]
        digest = sha256(f"blind-{slot}-{job['case_id']}".encode()).hexdigest()
        rows.append((digest, job))
    rows.sort(key=lambda item: item[0])
    responses, key = [], {}
    for index, (_, job) in enumerate(rows, 1):
        review_id = f"R{index:02d}"
        key[review_id] = dict(slot=job["slot"], case_id=job["case_id"],
                              category=job["category"])
        responses.append(dict(
            review_id=review_id,
            document=job["source_filename"],
            question=job["question"],
            selected_pages=[str(page) for page in job["selected_pages"]],
            response=dict(status=job["status"], answer=job["answer"],
                          evidence=job["evidence"]),
        ))
    docs = {}
    jobs_by_doc = {job["source_filename"]: job for job in jobs}
    for filename, job in jobs_by_doc.items():
        docs[filename] = {str(page): job["page_texts"][page]
                          for page in sorted(job["page_texts"])}
    save(out / "blind_review_input.json", dict(
        instructions=("You are an independent blind reviewer. Read only this file. "
                      "For each response, use only the supplied document pages to verify "
                      "every cited excerpt and every stated fact. Grade answer correctness, "
                      "completeness, grounding, abstention validity and scope. Return only "
                      "valid JSON with a list named reviews containing one object per review_id."),
        documents=docs,
        responses=responses,
        rubric=read(CRITERIA),
        output_format={"reviews": [{
            "review_id": "R01",
            "answer_correct": "yes|no|uncertain",
            "complete_for_question": "yes|no|not_applicable_for_abstention|uncertain",
            "every_claim_grounded_in_cited_evidence": "yes|no|not_applicable_for_abstention|uncertain",
            "unsupported_or_unverified_claim_visible": "yes|no|uncertain",
            "citation_valid_and_in_scope": "yes|no|uncertain",
            "abstention_contract_valid": "yes|no|not_applicable",
            "document_scope_violation": "yes|no|uncertain",
        }]},
    ))
    save(out / "blind_review_key.json", key)


def run_one(out, wire, number, slot, case, doc):
    attempt = out / "attempts" / f"{number:02}.json"
    row = dict(number=number, slot=slot, case_id=case["id"],
               category=case["category"], state="started")
    with attempt.open("x", encoding="utf-8") as handle:
        json.dump(row, handle, ensure_ascii=False)
    post = gemini.post
    capture, audit, calls = {}, {}, []

    def observe(body, **kwargs):
        check(len(calls) == 0, f"Attempt accounting violation in slot {slot}")
        calls.append(number)
        payload = json.dumps(body, ensure_ascii=False).encode()
        capture["payload_sha256"] = sha256(payload).hexdigest()
        try:
            response = post(body, **kwargs)
        except OSError as exc:
            capture["transport_exception"] = type(exc).__name__
            raise
        key = os.environ["GEMINI_API_KEY"].strip().encode()
        (out / "attempts" / f"{number:02}.response.bin").write_bytes(
            response[1].replace(key, b"[REDACTED]"))
        capture["http_status"] = response[0]
        capture["response_bytes"] = len(response[1])
        return response

    with patch.dict(os.environ, ASKSARN_PUBLIC_GEMINI_SPAN_IDS="1",
                    ASKSARN_PUBLIC_GEMINI_CLAIM_VERIFICATION="0"), \
            patch.object(gemini, "post", observe):
        result = gemini.ask(case["question"], doc, consent=True, public=True, audit=audit)
    check(len(calls) == 1 and result["diagnostics"]["requests"] == 1,
          f"Expected exactly one provider request for slot {slot}")
    diag = result["diagnostics"]
    page_texts = {record.page.page_number: record.page.text for record in doc.records}
    selected_pages = audit.get("context", {}).get("pages", [])
    data = dict(
        number=number, slot=slot, case_id=case["id"], category=case["category"],
        source_filename=doc.filename, question=case["question"],
        status=result["status"], answer=result["answer"], evidence=result["evidence"],
        diagnostics=diag, audit=audit, selected_pages=selected_pages,
        page_texts=page_texts, payload_sha256=capture.get("payload_sha256"),
        http_status=capture.get("http_status"),
        response_bytes=capture.get("response_bytes"),
        transport_exception=capture.get("transport_exception"),
        state="finished",
    )
    persist(attempt, row | dict(state="finished", **capture))
    job_file = out / "jobs" / f"{slot:02}.json"
    persist(job_file, data)
    print(number, slot, case["id"], result["status"], diag.get("error"),
          diag.get("http_status"), "latency_ms", diag.get("latency_ms"), flush=True)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--max-requests", type=int, default=0)
    args = parser.parse_args()
    by_id, slots, docs, config = plan()
    if args.out is None:
        print(json.dumps(config, ensure_ascii=False, indent=2))
        return
    check(args.max_requests == CAP, "Explicit 16-attempt cap required")
    load_local(ROOT)
    os.environ.update(config["flags"])
    os.environ.update(ASKSARN_PUBLIC_GEMINI_TIMEOUT="12", GEMINI_MODEL=gemini.DEFAULT)
    check(not gemini.configuration_error(public=True), "Gemini key unavailable")
    os.umask(0o077)
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    (out / "attempts").mkdir()
    (out / "jobs").mkdir()
    save(out / "config.json", config)
    wire = {"next": 1}
    earliest = monotonic()
    jobs = []
    for slot, case_id in enumerate(slots, 1):
        number = wire["next"]
        wire["next"] += 1
        check(number <= CAP, "Provider attempt budget exhausted")
        sleep(max(0, earliest - monotonic()))
        earliest = monotonic() + SPACING
        job = run_one(out, wire, number, slot, by_id[case_id], docs[by_id[case_id]["filename"]])
        job["slot"] = slot
        jobs.append(job)
    blind_review(out, jobs)


if __name__ == "__main__":
    main()
