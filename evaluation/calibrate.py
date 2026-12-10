"""Serial offline calibration. Never changes app defaults or saved baseline."""
from argparse import ArgumentParser
from dataclasses import asdict
from pathlib import Path
from statistics import mean
from time import perf_counter
from unittest.mock import patch

import answer
import catalog
from ingest import Page
from retrieve import Evidence, PageRecord, retrieve, read_pdf_records
from evaluation.run import DATA, check, hashes, predict, questions, read, unique
from evaluation.score import coverage, latency, write_csv

BASE = DATA.parent / "baseline"
GRID = [(i / 40, k) for i in range(11) for k in (1, 3, 5)]


def select(query, records, threshold, k):
    return retrieve(query, records, min_score=threshold)[:k]


def measure(g, hits, size, elapsed):
    facts = g["evidence"]
    pages = {}
    first = 0
    for rank, h in enumerate(hits, 1):
        if h.source_filename == g["document"]:
            pages[str(h.page_number)] = h.text
            if not first and coverage(facts, pages):
                first = rank
    found = coverage(facts, pages)
    return dict(id=g["id"], doc=g["document"], kind=g["type"], facts=len(facts),
                found=found, hit=int(bool(found)), complete=int(bool(facts) and found == len(facts)),
                rr=1/first if first else 0, count=len(hits), size=size, ms=elapsed,
                scores=[h.score for h in hits],
                pages=[f"{h.source_filename}:{h.page_number}" for h in hits])


def rate(a, b):
    return f"{a}/{b} ({100*a/b:.1f}%)" if b else "N/A"


def distribution(values):
    if not values:
        return "N/A"
    p = latency(values)
    return "/".join(f"{x:.4f}" for x in (min(values), p["p50"], p["p95"], max(values)))


def stats(rows):
    pos = [r for r in rows if r["facts"]]
    neg = [r for r in rows if not r["facts"]]
    scores = [s for r in neg for s in r["scores"]]
    return dict(hit=rate(sum(r["hit"] for r in pos),len(pos)),
                complete=rate(sum(r["complete"] for r in pos),len(pos)),
                spans=rate(sum(r["found"] for r in pos),sum(r["facts"] for r in pos)),
                mrr=round(mean(r["rr"] for r in pos),4) if pos else "N/A",
                returned=sum(r["count"] for r in rows),
                mean_pages=round(mean(r["count"] for r in rows),3),
                fraction=rate(sum(r["count"] for r in rows),sum(r["size"] for r in rows)),
                negative_any=rate(sum(bool(r["count"]) for r in neg),len(neg)),
                negative_pages=sum(r['count'] for r in neg), negative_scores=distribution(scores),
                latency_ms=distribution([r["ms"] for r in rows if r["ms"] is not None]))


def choose(grid, exclude=None):
    # Allow one lost complete question to reduce context. Break ties deterministically.
    costs = {}
    for config, rows in grid.items():
        sample = [r for r in rows if r["doc"] != exclude]
        costs[config] = (sum(r["complete"] for r in sample),sum(r["count"] for r in sample))
    best = max(c for c,_ in costs.values())
    return min((key for key,(c,_) in costs.items() if c >= best-1),
               key=lambda key:(costs[key][1],-costs[key][0],key[1],-key[0]))


def experiment(out):
    qs = questions(DATA)
    saved = read(BASE/"predictions.json")
    from hashlib import sha256
    check(sha256((DATA/"answer_key.json").read_bytes()).hexdigest()==read(BASE/"metrics.json")["key_sha256"], "key changed")
    check(hashes(DATA,qs)==saved["meta"]["inputs"], "inputs changed")
    control = predict(DATA,qs)
    old = unique(saved["predictions"])
    current = unique(control["predictions"])
    docs = {name:[PageRecord(name,Page(int(p),t)) for p,t in sorted(
        d["pages"].items(),key=lambda item:int(item[0]))] for name,d in control["documents"].items()}
    for q in qs:
        i = q["id"]
        raw = retrieve(q["question"],docs[q["document"]],min_score=0)
        expected = [asdict(h) for h in raw if h.score >= .25]
        check(expected == current[i]["ranked"] == old[i]["ranked"] and
              current[i]["answer"] == old[i]["answer"], "baseline mismatch "+i)

    gold = unique(read(DATA/"answer_key.json"))
    # Independent synthetic files only. Never combine live private sessions.
    pool = [record for name in docs for record in read_pdf_records(DATA/"pdf"/name)]
    check(sorted((r.source_filename,r.page.page_number,r.page.text) for r in pool) ==
          sorted((r.source_filename,r.page.page_number,r.page.text)
                 for records in docs.values() for r in records), "pool text mismatch")
    grid, details, groups = {}, [], []
    for mode, configs in [("single",GRID),("order",[(0,k) for k in (1,3,5)]),("pool",GRID)]:
        for threshold,k in configs:
            rows = []
            for q in qs:
                records = pool if mode=="pool" else docs[q["document"]]
                if mode=="order":
                    # Physical first k pages, including zero-overlap pages.
                    hits = [Evidence(r.source_filename,r.page.page_number,r.page.text,0)
                            for r in records[:k]]
                    elapsed = None
                else:
                    start = perf_counter()
                    hits = select(q["question"],records,threshold,k)
                    elapsed = (perf_counter()-start)*1000
                row = measure(gold[q["id"]],hits,len(records),elapsed)
                if mode=="order":
                    row["scores"] = []
                rows.append(row)
                if mode=="single":
                    details.append(dict(threshold=threshold,k=k,**row))
            if mode=="single":
                grid[threshold,k] = rows
            for group in ["all",*docs,"direct","paraphrase","multi_fact","unanswerable"]:
                subset = [r for r in rows if group in ("all",r["doc"],r["kind"])]
                groups.append(dict(mode=mode,threshold=threshold,k=k,group=group,
                                   pages_per_query=subset[0]["size"] if group in docs or mode=="pool" else "varies",
                                   **stats(subset)))
    reference = read(BASE/"metrics.json")
    for t, section in [(0,"pre_threshold_replay"),(.25,"overall")]:
        for k in (1,3):
            observed = stats(grid[t,k])
            for metric in ("hit","complete","spans"):
                check(observed[metric].split()[0] == reference[section][metric+str(k)],
                      "diagnostic parity failed")
    chosen = choose(grid)
    folds, held = [], []
    for name in docs:
        config = choose(grid,name)
        sample = [r for r in grid[config] if r["doc"]==name]
        held.extend(sample)
        folds.append(dict(document=name,threshold=config[0],k=config[1],**stats(sample)))

    def candidate(query, records, *, min_score=.25):
        return select(query,records,*chosen)

    # Serial TestClient only. predict_one observes this function and returns its hits unchanged.
    with patch.object(answer,"retrieve",candidate), patch.object(catalog,"retrieve",candidate):
        trial = predict(DATA,qs)
    changed = []
    for r, expected in zip(trial["predictions"], sorted(grid[chosen],key=lambda x:x["doc"]), strict=True):
        check(r["id"]==expected["id"] and [h["score"] for h in r["ranked"]]==expected["scores"],
              "candidate mismatch")
        if r["answer"] != old[r["id"]]["answer"]:
            changed.append(r["id"])
    out.mkdir(parents=True,exist_ok=True)
    write_csv(out/"groups.csv",groups)
    write_csv(out/"cases.csv",details)
    write_csv(out/"folds.csv",folds)
    lines = ["# Calibration measurements", "",f"Selected {chosen}. Changed final answers {changed}.",
             "",f"Held-out document folds pooled: {stats(held)}","",
             "|Cutoff|k|Hit|Complete|Spans|MRR|Mean pages|Negative any|Negative pages|",
             "|---|---|---|---|---|---|---|---|---|"]
    for (t,k),rows in grid.items():
        s = stats(rows)
        lines.append(f"|{t}|{k}|"+ "|".join(str(s[key]) for key in
                     ("hit","complete","spans","mrr","mean_pages","negative_any","negative_pages"))+"|")
    (out/"measurements.md").write_text("\n".join(lines)+"\n",encoding="utf8")


if __name__=="__main__":
    parser = ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path("evaluation/runs/calibration"))
    experiment(parser.parse_args().out)
