"""Run four serial private API arms, then score. No labels in prediction."""
import argparse
import csv
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
import subprocess
from unittest.mock import patch

import answer
import catalog
import private_upload
from extractive import choose
from retrieve import retrieve
from evaluation.run import DATA, check, hashes, predict, questions, read, save, unique
from evaluation.score import evaluate, latency, write_csv
import platform
from datetime import datetime, timezone

BASE = DATA.parent / "baseline"


def top(query, records, **kwargs):
    return retrieve(query, records, min_score=0)[:3]


def naive(query, records):
    return choose(query, answer.retrieve(query, records, min_score=0)[:3], gated=False)


def generate():
    qs = questions(DATA)
    check(hashes(DATA, qs) == read(BASE/"metrics.json")["meta"]["inputs"], "dataset mismatch")
    runs = {}
    for arm in "ABCD":
        with ExitStack() as stack:
            if arm == "B":
                for module in (answer, catalog):
                    stack.enter_context(patch.object(module, "retrieve", top))
            if arm == "C":
                stack.enter_context(patch.object(private_upload, "extract", naive))
            runs[arm] = predict(DATA, qs, strategy="extractive" if arm in "CD" else "rules")
            if arm in "CD":
                # The observer sees retrieve() immediately before the selector slices.
                for row in runs[arm]["predictions"] + runs[arm]["diagnostic"]:
                    row["ranked"] = row["ranked"][:3]
    return runs


def rate(n, total):
    return f"{n}/{total} ({100*n/total:.1f}%)" if total else "N/A"


def metrics(rows):
    yes = [r for r in rows if r["answerable"]]
    no = [r for r in rows if not r["answerable"]]
    attempted = [r for r in rows if r["answered"]]
    multi = [r for r in rows if r["type"] == "multi_fact"]

    def bounds(group):
        lower = sum(r["result"] == "correct" for r in group)
        upper = lower + sum(r["result"] == "pending" for r in group)
        return rate(lower,len(group)) + (" to "+rate(upper,len(group)) if upper != lower else "")

    times = latency(r["ms"] for r in rows)
    return dict(hit=rate(sum(bool(r["hits3"]) for r in yes),len(yes)),
                complete=rate(sum(r["hits3"]==r["facts"] for r in yes),len(yes)),
                answerable=bounds(yes), coverage=rate(len(attempted),len(rows)),
                precision=bounds(attempted), multi=bounds(multi),
                abstain=rate(sum(r["abstain"] for r in no),len(no)),
                false_abstain=rate(sum(r["abstain"] for r in yes),len(yes)),
                unsupported=rate(sum(r["answered"] for r in no),len(no)),
                provenance=rate(sum(r["valid"] for r in attempted),len(attempted)),
                complete_quote=rate(sum(r["cited"]==r["facts"] for r in yes),len(yes)),
                overall=bounds(rows), p50_ms=times["p50"],p95_ms=times["p95"],n=times["n"],
                **{s:sum(r["result"]==s for r in rows)
                   for s in ("correct","incorrect","pending","error")})


def score(out, runs):
    key = DATA/"answer_key.json"
    check(sha256(key.read_bytes()).hexdigest()==read(BASE/"metrics.json")["key_sha256"], "key mismatch")
    gold = unique(read(key))
    review = out/"review.csv"
    decisions = {}
    if review.exists():
        with review.open(encoding="utf-8-sig",newline="") as f:
            for r in csv.DictReader(f):
                pair = r["arm"],r["id"]
                check(pair not in decisions and pair[0] in runs and pair[1] in gold,"invalid review ID")
                decisions[pair] = r["human_verdict"].strip()
    baseline = unique(read(BASE/"predictions.json")["predictions"])
    rows, groups, rankings = [], [], {}
    for arm, run in runs.items():
        check(unique(run["predictions"]).keys()==gold.keys(),"missing cases")
        sample = []
        for r in run["predictions"]:
            i = r["id"]
            g = gold[i]
            check(all(g[k]==r[k] for k in ("question","document")),i)
            if arm=="A":
                check(all(r[k]==baseline[i][k] for k in ("answer","ranked")),i)
            elif arm=="B":
                rankings[i] = r["ranked"][:3]
            else:
                check(r["ranked"][:3]==rankings[i],i)
            doc = run["documents"][g["document"]]
            auto = evaluate(g,r,doc)
            verdict = decisions.get((arm,i),"")
            final = evaluate(g,r,doc,verdict)
            reason = ("Check all requested facts, units, conditions and citation against the page"
                      if auto["result"]=="pending" else auto["primary"])
            rows.append(dict(arm=arm,automatic=auto["result"],reason=reason,human_verdict=verdict,**final))
            sample.append(final)
        for group in ["all",*run["documents"],"direct","paraphrase","multi_fact","unanswerable"]:
            groups.append(dict(arm=arm,group=group,**metrics(
                [r for r in sample if group in ("all",r["document"],r["type"])])))
    if not review.exists():
        write_csv(review,rows)
    write_csv(out/"scored.csv",rows)
    write_csv(out/"metrics.csv",groups)
    changes = {}
    for r in rows:
        changes.setdefault(r["id"],dict(id=r["id"]))[r["arm"]] = r["result"]
    write_csv(out/"changes.csv",list(changes.values()))
    for row in groups:
        if row["group"]=="all":
            print(row)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path("evaluation/runs/selection"))
    parser.add_argument("--score-only",action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    path = args.out/"runs.json"
    if not args.score_only:
        check(not path.exists() and not (args.out/"review.csv").exists(),"choose a fresh output directory")
        save(path,dict(commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
                       dataset="AskSarn-Selectable dev v1", python=platform.python_version(),
                       utc=datetime.now(timezone.utc).isoformat(),
                       key_sha256=sha256((DATA/"answer_key.json").read_bytes()).hexdigest(),
                       inputs=hashes(DATA,questions(DATA)),runs=generate()))
    saved = read(path)
    check(saved["inputs"]==hashes(DATA,questions(DATA)),"inputs changed")
    check(saved["key_sha256"]==sha256((DATA/"answer_key.json").read_bytes()).hexdigest(),"labels changed")
    score(args.out,saved["runs"])
