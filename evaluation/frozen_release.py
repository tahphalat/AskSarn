"""Offline preflight and resumable frozen comparison using external artifacts."""
import argparse
from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import time

from catalog import load
import extractive
import gemini
from evaluation.gemini_run import load_local, persist
from evaluation.run import check, read
from evaluation.score import norm, latency

POLICIES = {
    "นโยบายจองห้องบันทึกเสียง": "audio-room.pdf",
    "นโยบายจองห้องถ่ายทอดสด": "live-room.pdf",
}


def scope(question):
    matches = [name for title, name in POLICIES.items() if f"“{title}”" in question]
    check(len(matches) == 1, "Expected one explicitly named policy")
    return matches[0]


def freeze(data, out):
    gold = read(data / "holdout_key.json")
    docs = {name: load(data / name) for name in POLICIES.values()}
    check(len(gold)==12 and len({r["id"] for r in gold})==12
          and sum(r["answerable"] for r in gold)==7, "Expected 12 unique cases, 7 answerable")
    questions = []
    for r in gold:
        name = scope(r["question"])
        questions.append({k:r[k] for k in ("id","question")} | {"document":name})
        check(bool(r["acceptable_evidence"])==r["answerable"], f"{r['id']} label inconsistent")
        for e in r["acceptable_evidence"]:
            pages = {p.page.page_number:p.page.text for p in docs[name].records}
            check(e["source_filename"]==name and norm(e["evidence_quote"]) in
                  norm(pages.get(e["page_number"],"")), f"{r['id']} labeled evidence missing")
    manifest = dict(commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
                    model=gemini.model(), version=gemini.VERSION, prompt=gemini.PROMPT,
                    generation=gemini.settings(), retrieval="positive overlap top 3, explicit policy",
                    scoring="Complete facts and semantically sufficient verbatim citations; errors score zero",
                    hashes={n:sha256((data/n).read_bytes()).hexdigest()
                            for n in [*docs,"holdout_key.json"]})
    path = out/"manifest.json"
    if path.exists():
        check(read(path)==manifest and read(out/"questions.json")==questions,"Frozen manifest mismatch")
    else:
        out.mkdir(parents=True,exist_ok=True)
        persist(out/"questions.json",questions)
        persist(path,manifest)
    print(manifest["commit"],manifest["model"],manifest["hashes"],"7 positive / 5 negative")


def infer(data, out):
    manifest = read(out/"manifest.json")
    check(gemini.model()==manifest["model"] and gemini.PROMPT==manifest["prompt"]
          and gemini.settings()==manifest["generation"],"Provider settings differ")
    check(not gemini.configuration_error(),"Cloud configuration unavailable")
    docs = {name:load(data/name) for name in POLICIES.values()}
    check(all(doc.revision==manifest["hashes"][name] for name,doc in docs.items()),"PDF drift")
    for q in read(out/"questions.json"):
        target = out/(q["id"]+".json")
        if target.exists() and not read(target).get("quota_pause"):
            continue
        if target.exists():
            time.sleep(max(0,min(13,read(target)["resume_at"]-time.time())))
            if read(target)["resume_at"]>time.time():
                print("Quota pause still active")
                return
        question, doc = q["question"], docs[q["document"]]
        start = time.perf_counter()
        ranked = gemini.candidates(question,doc.records)
        check(ranked==extractive.answer.retrieve(question,doc.records,min_score=0)[:3],
              "D and E candidates differ")
        d = asdict(extractive.choose(question,ranked))
        d_ms = (time.perf_counter()-start)*1000
        attempts = read(target)["attempts"] if target.exists() else []
        attempts.append({"status":"uncertain"})
        row = dict(id=q["id"],document=doc.filename,ranked=[asdict(h) for h in ranked],
                   D=d,D_ms=d_ms,attempts=attempts)
        persist(target,row)
        start = time.perf_counter()
        result = gemini.ask(question,doc,consent=True)
        row.update(E=result,E_ms=(time.perf_counter()-start)*1000)
        attempts[-1] = result["diagnostics"]
        diag = result["diagnostics"]
        if diag.get("http_status")==429:
            row.update(quota_pause=True,resume_at=time.time()+max(60,diag.get("retry_after_s",0)))
        persist(target,row)
        print(q["id"],d["status"],result["status"],diag["error"],flush=True)
        if row.get("quota_pause") or diag.get("error") in ("access_denied","request_rejected"):
            return
        time.sleep(13)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode",choices=("freeze","infer"))
    parser.add_argument("data",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--config",type=Path)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    check(all(not p.resolve().is_relative_to(repo) for p in (args.data,args.out)),
          "Holdout inputs and outputs must be external")
    if args.config:
        load_local(args.config)
    {"freeze":freeze,"infer":infer}[args.mode](args.data,args.out)
