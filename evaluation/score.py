"""Conservative scoring. Citation proxies never settle semantic equivalence."""
from collections import Counter
import csv
import json
from math import ceil
import unicodedata


def norm(text):
    digits = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
    return " ".join(unicodedata.normalize("NFC", text).translate(digits).split())


def coverage(facts, pages):
    return sum(norm(f["quote"]) in norm(pages.get(str(f["page"]), "")) for f in facts)


def evaluate(g, r, doc, decision=""):
    facts = g["evidence"]
    n = len(facts)
    name = g["document"]
    row = dict(id=g["id"], document=name, type=g["type"], answerable=bool(n),
               question=g["question"], expected=g["expected_answer"], facts=n,
               available=coverage(facts, doc["pages"]), gold=json.dumps(facts, ensure_ascii=False),
               ranks=str([(h["source_filename"],h["page_number"]) for h in r["ranked"]]))
    for k in (1,3):
        pages = {str(h["page_number"]):h["text"] for h in r["ranked"][:k]
                 if h["source_filename"] == name}
        row[f"pages{k}"] = len(set(g["pages"]) & set(map(int,pages)))
        row[f"all_pages{k}"] = bool(n and row[f"pages{k}"] == len(set(g["pages"])))
        row[f"hits{k}"] = coverage(facts,pages)
    a = r.get("answer", {})
    quote, page = a.get("quote") or "", a.get("page_number")
    link = r.get("citation")
    answered = a.get("status") == "answered"
    abstain = a.get("status") == "no_evidence" and not any((quote,page,link,a.get("source_filename")))
    error = r.get("error") or ("" if answered or abstain else "invalid response")
    valid = bool(answered and quote and a.get("source_filename")==name
                 and quote in doc["pages"].get(str(page),"")
                 and link == f"{doc.get('pdf')}#page={page}")
    cited = coverage(facts,{str(page):quote}) if valid else 0
    exact = bool(n and valid and norm(quote)==norm(g["expected_answer"]))
    issues = []
    if doc.get("error"):
        issues.append("ingestion failure")
    if error:
        issues.append("execution error")
        answered = abstain = False
        result = "error"
    elif not n:
        result = "correct" if abstain else "incorrect"
        if answered:
            issues.append("unsupported answer")
    else:
        if row["available"] < n:
            issues.append("extraction mismatch")
        if row["hits3"] < n:
            issues.append("incomplete retrieval" if row["hits3"] else "retrieval miss")
        if abstain:
            issues.append("false abstention")
            result = "incorrect"
        elif not valid:
            issues.append("incorrect citation")
            result = "incorrect"
        elif exact and cited == n:
            result = "correct"
        else:
            if cited < n:
                issues.append("citation coverage needs review")
            issues.append("human review")
            result = "pending"
    if decision:
        if result != "pending" or decision not in ("correct","incorrect"):
            raise ValueError("Invalid review for "+g["id"])
        result = decision
        issues = [i for i in issues if "review" not in i]
        if result == "incorrect":
            issues.append("incorrect answer or incomplete citation")
    return dict(**row, answered=answered, abstain=abstain, error=error, quote=quote, page=page,
                citation=link, valid=valid, cited=cited, exact=exact, result=result,
                primary=issues[0] if issues else "pass", secondary="; ".join(issues[1:]),
                ms=r.get("ms"), retrieval_ms=r.get("retrieval_ms"))


def ratio(a,b):
    return f"{a}/{b}" if b else "N/A (0/0)"


def summary(rows):
    yes = [r for r in rows if r["answerable"]]
    no = [r for r in rows if not r["answerable"]]
    emitted = [r for r in rows if r["answered"]]
    correct = sum(r["result"]=="correct" for r in rows)
    pending = sum(r["result"]=="pending" for r in rows)
    tn = sum(r["abstain"] for r in no)
    total = sum(r["facts"] for r in yes)
    m = dict(always_abstain=ratio(len(no),len(rows)), correct=ratio(correct,len(rows)), upper=ratio(correct+pending,len(rows)),
             pending=pending, errors=sum(bool(r["error"]) for r in rows),
             answerable=ratio(correct-tn,len(yes)), answerable_upper=ratio(correct-tn+pending,len(yes)),
             available=ratio(sum(r["available"] for r in yes),total),
             false_abstention=ratio(sum(r["abstain"] for r in yes),len(yes)),
             abstention_precision=ratio(tn,sum(r["abstain"] for r in rows)),
             abstention_recall=ratio(tn,len(no)),
             unsupported_on_unanswerable=ratio(sum(r["answered"] for r in no),len(no)),
             incorrect=sum(r["result"]=="incorrect" for r in rows),
             unsupported_per_emitted=ratio(sum(r["answered"] for r in no),len(emitted)),
             citation_provenance=ratio(sum(r["valid"] for r in emitted),len(emitted)),
             exact_proxy=ratio(sum(r["exact"] for r in yes),len(yes)),
             complete_cited=ratio(sum(r["cited"]==r["facts"] for r in yes),len(yes)))
    for k in (1,3):
        hits = [r[f"hits{k}"] for r in yes]
        m[f"page_hit{k}"] = ratio(sum(bool(r[f"pages{k}"]) for r in yes),len(yes))
        m[f"all_pages{k}"] = ratio(sum(r[f"all_pages{k}"] for r in yes),len(yes))
        m[f"hit{k}"] = ratio(sum(bool(h) for h in hits),len(yes))
        m[f"complete{k}"] = ratio(sum(h==r["facts"] for h,r in zip(hits,yes)),len(yes))
        m[f"spans{k}"] = ratio(sum(hits),total)
    return m


def latency(values):
    v = sorted(x for x in values if x is not None)
    return dict(n=len(v), **{f"p{k}":v[ceil(k*len(v)/100)-1] if v else None for k in (50,95)})


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def before_cutoff(run, gold):
    """Replay positive overlaps on saved pages. Never feed these hits to the app."""
    from dataclasses import asdict
    from ingest import Page
    from retrieve import PageRecord, retrieve

    rows = []
    for prediction in run["predictions"]:
        name = prediction["document"]
        doc = run["documents"][name]
        records = [PageRecord(name, Page(int(n), text)) for n,text in doc["pages"].items()]
        ranked = [asdict(h) for h in retrieve(prediction["question"], records, min_score=0)]
        rows.append(evaluate(gold[prediction["id"]], dict(prediction, ranked=ranked), doc))
    return {k:v for k,v in summary(rows).items() if k.startswith(("hit","complete1","complete3","spans","page_hit","all_pages"))}


def report(out, run, gold, checksum):
    review = out/"review.csv"
    decisions = {}
    if review.exists():
        with review.open(encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                if r["id"] in decisions or r["id"] not in gold:
                    raise ValueError("Unknown or duplicate review ID")
                decisions[r["id"]] = r["decision"].strip()
    docs = run["documents"]
    rows = [evaluate(gold[r["id"]],r,docs[r["document"]],decisions.get(r["id"],""))
            for r in run["predictions"]]
    if not review.exists():
        write_csv(review,[dict(id=r["id"],automatic=r["result"],decision="",notes="",
                               question=r["question"],expected=r["expected"],quote=r["quote"],
                               citation=r["citation"],gold=r["gold"]) for r in rows])
    write_csv(out/"cases.csv",rows)
    times = {name:d["ms"] for name,d in docs.items()}
    m = dict(meta=run["meta"], key_sha256=checksum, processed=len(rows),
             documents=ratio(sum("error" not in d for d in docs.values()),len(docs)),
             pages=ratio(sum(len(d["pages"]) for d in docs.values()),sum(d["total"] for d in docs.values())),
             ingestion_ms=times, upload=latency(times.values()),
             request=latency(r["ms"] for r in rows), retrieval=latency(r["retrieval_ms"] for r in rows),
             outcomes=Counter(r["result"] for r in rows),
             overall=summary(rows), failures=Counter(r["primary"] for r in rows))
    m["pre_threshold_replay"] = before_cutoff(run,gold)
    for field in ("document","type","answerable"):
        m[field]={str(v):summary([r for r in rows if r[field]==v]) for v in sorted({r[field] for r in rows})}
    (out/"metrics.json").write_text(json.dumps(m,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    lines=["# Private upload development baseline", "",run["meta"]["commit"],"",
           "Official retrieval uses actual ranked candidates after 0.25. The separate replay recomputes positive overlaps without that cutoff. Only final answers count for correctness. Development data cannot establish generalization.", "",
           f"Documents {m['documents']}, searchable pages {m['pages']}. Zero denominators mean unavailable.",
           "", "|Group|Correct|Any evidence @1|Any @3|Complete @3|False abstentions|Pending|Errors|",
           "|---|---|---|---|---|---|---|---|"]
    for label,s in [("All",m["overall"]),*m["document"].items(),*m["type"].items()]:
        lines.append("|"+label+"|"+"|".join(str(s[k]) for k in
                     ("correct","hit1","hit3","complete3","false_abstention","pending","errors"))+"|")
    for field in ("overall","pre_threshold_replay","failures","ingestion_ms","upload","request","retrieval"):
        lines.extend(["","## "+field,""]+[f"- {k} = {v}" for k,v in m[field].items()])
    lines.extend(["","## Additional leave probes (excluded)",""])
    for r in run["diagnostic"]:
        lines.extend([r["question"],"",str([(h["page_number"],round(h["score"],4)) for h in r["ranked"]]),
                      str(r.get("answer",r.get("error"))),""])
    lines.append("Local TestClient milliseconds. See evaluation/README.md for scoring, timing and limitations.")
    (out/"report.md").write_text("\n".join(lines)+"\n",encoding="utf8")
