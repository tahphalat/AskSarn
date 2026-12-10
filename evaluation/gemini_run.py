"""Synthetic-only PR5.2 preparation. Default dry run has no transport calls."""
import argparse
import csv
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import os
from unittest.mock import patch

from fastapi.testclient import TestClient
import app
from time import perf_counter

import gemini
from catalog import load
from evaluation.run import DATA, check, hashes, questions, read, save, unique
from evaluation.score import latency, write_csv

REFERENCE = DATA.parent / "selection_results" / "runs.json"


def plan():
    rows = questions(DATA)
    reference = read(REFERENCE)
    inputs = hashes(DATA, rows)
    check(inputs == reference["inputs"], "Synthetic input hashes changed")
    old = unique(reference["runs"]["D"]["predictions"])
    check(old.keys() == unique(rows).keys(), "Question IDs changed")
    docs = {q["document"]: None for q in rows}
    for name in docs:
        docs[name] = load(DATA / "pdf" / name)
    for q in rows:
        hits = gemini.candidates(q["question"], docs[q["document"]].records)
        check([asdict(h) for h in hits] == old[q["id"]]["ranked"], "Candidate mismatch "+q["id"])
    config = dict(inputs=inputs, model=gemini.model(), version=gemini.VERSION,
                  prompt=gemini.PROMPT, generation=gemini.settings(), timeout=gemini.TIMEOUT,
                  retrieval="positive overlap top 3", retries=0,
                  commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip())
    return rows, docs, config


def through_api(q, doc):
    # Serial, synthetic-only. Check the actual upload against the frozen input
    # before the single outbound call. Keep rejected structured proposals local.
    audit = {}
    original = gemini.ask

    def observe(question, uploaded, *, consent):
        check(question == q["question"] and uploaded.revision == doc.revision
              and gemini.candidates(question,uploaded.records) ==
                  gemini.candidates(question,doc.records), "private scope mismatch")
        return original(question,uploaded,consent=consent,audit=audit)

    with patch.dict(os.environ, ASKSARN_PRIVATE="1"), patch.object(gemini,"ask",observe), TestClient(
        app.app,base_url="http://127.0.0.1",client=("127.0.0.1",1),headers={"X-AskSarn":"local"}
    ) as client:
        client.get("/private").raise_for_status()
        upload = client.post("/private/files",content=doc.data,headers={
            "Content-Type":"application/pdf","X-Filename":doc.filename})
        upload.raise_for_status()
        path = "/private/files/"+upload.json()["id"]
        try:
            start = perf_counter()
            response = client.post(path,json={"question":q["question"],"cloud_consent":True})
            elapsed = (perf_counter()-start)*1000
            response.raise_for_status()
            return dict(id=q["id"],pipeline_ms=elapsed,**response.json()["cloud"],**audit)
        finally:
            client.delete(path).raise_for_status()


def execute(out, rows, docs, config, limit):
    check(not gemini.configuration_error(), "Cloud configuration missing or disabled")
    out.mkdir(parents=True, exist_ok=True)
    manifest = out/"config.json"
    if manifest.exists():
        check(read(manifest)==config, "Configuration changed. Do not mix runs.")
    else:
        save(manifest,config)
    sent = 0
    for q in rows:
        if sent >= limit:
            break
        path = out/(q["id"]+".json")
        if path.exists():
            continue
        # Reserve before transmission. An interrupted call has unknown billing.
        with path.open("x",encoding="utf8") as f:
            json.dump(dict(id=q["id"],status="uncertain"),f)
        result = through_api(q,docs[q["document"]])
        sent += result["diagnostics"]["requests"]
        tmp = path.with_suffix(".tmp")
        save(tmp,result)
        tmp.replace(path)
        if result["status"]=="error":
            break


def review(out, rows):
    # Only the scoring stage opens the key.
    reference = read(REFERENCE)
    key = DATA/"answer_key.json"
    check(sha256(key.read_bytes()).hexdigest()==reference["key_sha256"],"Key changed")
    gold = unique(read(key))
    old = unique(reference["runs"]["D"]["predictions"])
    previous = {}
    path = out/"review.csv"
    if path.exists():
        with path.open(encoding="utf-8-sig",newline="") as f:
            previous = unique(csv.DictReader(f))
    records, provider, pipeline = [], [], []
    calls = tokens = known = 0
    for q in rows:
        i = q["id"]
        file = out/(i+".json")
        result = read(file) if file.exists() else {"status":"not_run"}
        status = result["status"]
        d = result.get("diagnostics",{})
        calls += d.get("requests",0)
        if d.get("requests"):
            provider.append(d["provider_ms"])
        if "pipeline_ms" in result:
            pipeline.append(result["pipeline_ms"])
        if "totalTokenCount" in d.get("tokens",{}):
            tokens += d["tokens"]["totalTokenCount"]
            known += 1
        verdict = previous.get(i,{}).get("human_verdict","")
        check(verdict in ("","correct","incorrect"),"Invalid review")
        g = gold[i]
        outcome = status
        if status=="answered":
            outcome = (verdict or "pending") if g["answerable"] else "incorrect"
        elif status=="no_evidence":
            outcome = "incorrect" if g["answerable"] else "correct"
        records.append(dict(**q,status=status,outcome=outcome,human_verdict=verdict,
                            answer=result.get("answer",""),error=d.get("error"),
                            citations=json.dumps(result.get("evidence",[]),ensure_ascii=False),
                            expected=g["expected_answer"],gold=json.dumps(g["evidence"],ensure_ascii=False),
                            extractive=json.dumps(old[i]["answer"],ensure_ascii=False)))
    write_csv(path,records)
    from collections import Counter
    summary = dict(outcomes=dict(Counter(r["outcome"] for r in records)),requests=calls,
                   reported_tokens=tokens if known else None,requests_with_usage=known,
                   provider_ms=latency(provider),pipeline_ms=latency(pipeline))
    save(out/"summary.json",summary)
    print(summary)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path("evaluation/runs/gemini"))
    parser.add_argument("--live-synthetic",action="store_true")
    parser.add_argument("--max-requests",type=int,default=0)
    args = parser.parse_args()
    rows, docs, config = plan()
    remaining = sum(bool(gemini.candidates(q["question"],docs[q["document"]].records))
                    for q in rows if not (args.out/(q["id"]+".json")).exists())
    print(f"{len(rows)} matched D. Remaining planned calls: {remaining}")
    if not args.live_synthetic:
        print("Offline only. No provider requests.")
        if (args.out/"config.json").exists():
            review(args.out,rows)
        return
    check(1 <= args.max_requests <= len(rows),"Explicit request cap required")
    execute(args.out,rows,docs,config,args.max_requests)
    review(args.out,rows)


if __name__=="__main__":
    main()
