"""Synthetic-only PR5.2 preparation. Default dry run has no transport calls."""
import argparse
import time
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
    root = DATA.parents[1]
    sources = list(root.glob("*.py")) + [Path(__file__), root/"requirements.txt"]
    code = {p.name: sha256(p.read_text(encoding="utf8").encode()).hexdigest() for p in sources}
    config = dict(code=code, inputs=inputs, model=gemini.model(), version=gemini.VERSION,
                  prompt=gemini.PROMPT, generation=gemini.settings(), timeout=gemini.TIMEOUT,
                  retrieval="positive overlap top 3", attempt_cap=65, retry="bounded HTTP backoff", spacing_s=13,
                  commit=subprocess.check_output(
                      ["git","rev-parse","HEAD"], text=True, cwd=root,
                      env={k:v for k,v in os.environ.items()
                           if k != "GEMINI_API_KEY" and not k.startswith("GIT_CONFIG_")}
                  ).strip())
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


def load_local(root):
    # Explicit live CLI only. Never execute shell syntax or import arbitrary settings.
    path = root / ".env"
    if path.is_dir():
        path = path / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, _, value = line.partition("=")
            name = name.strip()
            if name in {"GEMINI_API_KEY", "GEMINI_MODEL"}:
                os.environ.setdefault(name, value.strip().strip(chr(34) + chr(39)))


def persist(path, value):
    tmp = path.with_suffix(".tmp")
    save(tmp, value)
    tmp.replace(path)


def execute(out, rows, docs, config, limit):
    check(not gemini.configuration_error(), "Cloud configuration missing or disabled")
    out.mkdir(parents=True, exist_ok=True)
    manifest = out/"config.json"
    if manifest.exists():
        check(read(manifest)==dict(config,commit=read(manifest)["commit"]), "Configuration changed. Do not mix runs.")
    else:
        save(manifest,config)
    files = [out/(q["id"]+".json") for q in rows]
    saved = [read(f) for f in files if f.exists()]
    used = sum(len(r["attempts"]) for r in saved)
    earliest = max((r.get("resume_at",0) for r in saved),default=0)
    left = max(0,min(limit,65-used))
    for q,path in zip(rows,files):
        prior = read(path) if path.exists() else {}
        if prior and not prior.get("retryable"):
            continue
        attempts = prior.get("attempts",[])
        while left:
            wait = earliest-time.time()
            if wait > 120:
                print("Provider pause. Resume after",time.ctime(earliest))
                return
            if wait > 0:
                time.sleep(wait)
            attempts.append(dict(status="uncertain"))
            persist(path,dict(id=q["id"],status="uncertain",attempts=attempts))
            result = through_api(q,docs[q["document"]])
            left -= 1
            d = result["diagnostics"]
            attempts[-1] = dict(status=result["status"],pipeline_ms=result["pipeline_ms"],**d)
            daily = d["error"] == "quota_exhausted"
            transient = d.get("http_status") in (429,500,502,503,504)
            delay = max(13, d.get("retry_after_s",0), 30 * min(len(attempts),4) if transient else 0)
            earliest = time.time()+delay
            result.update(attempts=attempts,resume_at=earliest,retryable=transient)
            persist(path,result)
            print(q["id"],result["status"],d["error"],flush=True)
            if daily or (transient and len(attempts)>=2):
                return
            if not transient:
                if result["status"]=="error":
                    return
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
        for attempt in result.get("attempts",[]):
            calls += attempt.get("requests",0)
            if attempt.get("provider_ms") is not None:
                provider.append(attempt["provider_ms"])
            if "pipeline_ms" in attempt:
                pipeline.append(attempt["pipeline_ms"])
            if "totalTokenCount" in attempt.get("tokens",{}):
                tokens += attempt["tokens"]["totalTokenCount"]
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
    if args.live_synthetic:
        load_local(DATA.parents[1])
    rows, docs, config = plan()
    remaining = sum(bool(gemini.candidates(q["question"],docs[q["document"]].records))
                    for q in rows if not (f := args.out/(q["id"]+".json")).exists() or read(f).get("retryable"))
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
