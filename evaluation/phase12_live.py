"""Paired evaluation of ranked top-7 and bounded full-document public Gemini."""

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
from evaluation.run import check, read, save
from retrieve import retrieve

ROOT = Path(__file__).resolve().parents[1]
HOLDOUT = ROOT / "evaluation/phase12_holdout.json"
DOCS = ROOT / "evaluation/multidomain_mini_v1/documents"
FLAG = "ASKSARN_PUBLIC_GEMINI_FULL_DOCUMENT"
MAX_REQUESTS = 22
ANCHOR = dict(
    id="ANCHOR", category="enumeration", filename="japanese-cookbook.pdf",
    question="เมนูไหนใช้ไก่บ้าง", expected_behavior="answer",
    required_facts=["ราเม็งโชยุ", "ข้าวแกงกะหรี่ญี่ปุ่น", "ข้าวหน้าไก่กับไข่",
                    "ไก่เทริยากิ", "ไข่ตุ๋นญี่ปุ่น"],
    evidence=[dict(page=page, quote=quote) for page, quote in (
        (3, "สะโพกไก่ไร้หนังและกระดูก"), (4, "สะโพกไก่ไร้กระดูกหั่นชิ้น"),
        (6, "เนื้อสะโพกไก่หั่นชิ้น"), (7, "สะโพกไก่ติดหนังเลาะกระดูก"),
        (11, "อกไก่หั่นเต๋า"),
    )],
)


def plan():
    holdout = read(HOLDOUT)
    check(len(holdout) == len({case["id"] for case in holdout}) == 8,
          "Expected eight independent holdout cases")
    direct = next(case for case in holdout if case["category"] == "direct")
    cases = [ANCHOR, direct, ANCHOR, ANCHOR, *(case for case in holdout if case != direct)]
    docs = {name: load(DOCS / name) for name in {case["filename"] for case in cases}}
    for case in cases:
        doc = docs[case["filename"]]
        texts = {record.page.page_number: record.page.text for record in doc.records}
        check(all(item["quote"] in texts[item["page"]] for item in case["evidence"]),
              f"Gold quote mismatch for {case['id']}")
    pairs = []
    for index, case in enumerate(cases, 1):
        arms = ("ranked7", "full") if index % 2 else ("full", "ranked7")
        pairs.extend(dict(pair=index, arm=arm, case=case) for arm in arms)
    config = dict(
        holdout_sha256=sha256(HOLDOUT.read_bytes()).hexdigest(),
        script_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
        engine_sha256=sha256((ROOT / "gemini.py").read_bytes()).hexdigest(),
        docs={name: doc.revision for name, doc in docs.items()},
        model=gemini.DEFAULT, prompt=gemini.VERSION, timeout_s=12,
        stages={"smoke": 4, "expand": MAX_REQUESTS}, minimum_spacing_s=11,
    )
    return pairs, docs, config


def ranked7(question, records):
    # The local default remains top-3. The diagnostic comparison varies context only.
    return retrieve(question, records, min_score=0)[:7]


def run_case(job, doc, directory, number):
    case, arm = job["case"], job["arm"]
    path = directory / f"{number:02}.json"
    journal = dict(number=number, pair=job["pair"], arm=arm, case_id=case["id"], state="started")
    with path.open("x", encoding="utf-8") as stream:
        json.dump(journal, stream)
    audit = {}
    reply = {}
    original = gemini.post
    key = os.environ["GEMINI_API_KEY"].strip().encode()

    def capture(body, **kwargs):
        reply["payload_sha256"] = sha256(json.dumps(body, ensure_ascii=False).encode()).hexdigest()
        try:
            status, raw, *delay = original(body, **kwargs)
        except OSError as exc:
            reply["transport_exception"] = type(exc).__name__
            raise
        (directory / f"{number:02}.response.bin").write_bytes(raw.replace(key, b"[REDACTED]"))
        if status == 200:
            try:
                version = json.loads(raw).get("modelVersion")
                if isinstance(version, str) and key not in version.encode():
                    reply["provider_model"] = version
            except (ValueError, AttributeError):
                pass
        return (status, raw, *delay)

    with patch.dict(os.environ, {FLAG: "1" if arm == "full" else "0"}), \
            patch.object(gemini, "candidates", ranked7), patch.object(gemini, "post", capture):
        result = gemini.ask(case["question"], doc, consent=True, public=True, audit=audit)
    result = dict(journal, state="finished", **result, **audit, **reply)
    persist(path, result)
    print(number, case["id"], arm, result["status"], result["diagnostics"]["error"], flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("smoke", "expand"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--max-requests", type=int, default=0)
    args = parser.parse_args()
    jobs, docs, config = plan()
    if args.stage is None:
        print(json.dumps(config, ensure_ascii=False, indent=2))
        return
    check(args.out is not None and (4 if args.stage == "smoke" else MAX_REQUESTS)
          <= args.max_requests <= MAX_REQUESTS, "Explicit request budget required")
    load_local(ROOT)
    os.environ.update(ASKSARN_PUBLIC_GEMINI="1", ASKSARN_ALLOW_CLOUD="1",
                      GEMINI_MODEL=gemini.DEFAULT, ASKSARN_PUBLIC_GEMINI_TIMEOUT="12")
    check(not gemini.configuration_error(public=True), "Gemini key unavailable")
    os.umask(0o077)
    out = args.out
    if args.stage == "smoke":
        out.mkdir(parents=True)
        save(out / "config.json", config)
        start, end = 0, 4
    else:
        check(read(out / "config.json") == config, "Frozen evaluation inputs changed")
        previous = [read(out / f"{i:02}.json") for i in range(1, 5)]
        check(all(row["state"] == "finished" and row["diagnostics"].get("http_status") == 200
                  for row in previous), "Smoke must complete without transport errors")
        check(not (out / "05.json").exists(), "Expand already attempted")
        start, end = 4, MAX_REQUESTS
        sleep(11)
    earliest = monotonic()
    for index in range(start, end):
        sleep(max(0, earliest - monotonic()))
        earliest = monotonic() + 11
        job = jobs[index]
        row = run_case(job, docs[job["case"]["filename"]], out, index + 1)
        if row["diagnostics"].get("http_status") != 200:
            break


if __name__ == "__main__":
    main()
