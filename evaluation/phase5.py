"""Export only synthetic predictions. Rebuild comparisons offline without credentials."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
from pathlib import Path

from evaluation.gemini_run import DATA, REFERENCE, plan
from evaluation.run import check, read, save, unique
from evaluation.score import latency, norm, write_csv

OUT = DATA.parent / "phase5_results"


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def export(run):
    rows, docs, config = plan()
    frozen = read(run / "config.json")
    check(config["inputs"] == frozen["inputs"], "Changed inputs")
    predictions = {}
    for q in rows:
        i = q["id"]
        path = run / (i + ".json")
        if not path.exists():
            continue
        r = read(path)
        doc = docs[q["document"]]
        spans = []
        for e in r.get("evidence", []):
            suffix = f"/{doc.revision}#page={e['page_number']}"
            check(e["citation"].startswith("/private/files/") and e["citation"].endswith(suffix),
                  "Incorrect revision or page")
            spans.append({k:e[k] for k in ("candidate_id","quote","source_filename","page_number")})
        predictions[i] = dict(status=r["status"], answer=r.get("answer",""),
                              evidence=spans, attempts=r["attempts"])
        if r["status"] == "error" and "proposal" in r:
            predictions[i]["rejected_proposal"] = r["proposal"]
    save(OUT / "snapshot.json", dict(config=frozen, predictions=predictions))


def judge(g, r, ranked, note):
    status = r["status"]
    spans = r.get("evidence", [])
    for e in spans:
        pages = {str(j):p for j,p in enumerate(ranked,1)}
        p = pages.get(e["candidate_id"])
        check(p and p["source_filename"] == e["source_filename"] == g["document"]
              and p["page_number"] == e["page_number"] and e["quote"].strip()
              and e["quote"] in p["text"], "Invalid provenance")
    check(status in ("answered","no_evidence","error","uncertain","not_run"), "Unknown status")
    if status not in ("answered","no_evidence"):
        return status, status
    if status == "no_evidence":
        check(not spans and not r.get("answer"), "Invalid abstention")
        result = "incorrect" if g["answerable"] else "correct"
    elif not g["answerable"]:
        check(spans and r["answer"].strip(), "Missing citation")
        result = "incorrect"
    else:
        check(spans and r["answer"].strip(), "Missing citation")
        covered = all(any(e["page_number"] == f["page"] and norm(f["quote"]) in norm(e["quote"])
                          for e in spans) for f in g["evidence"])
        exact = norm(r["answer"]) == norm(g["expected_answer"])
        result = "correct" if exact and covered else "pending"
    human = note.get("human","")
    suggested = note.get("ai","")
    check(all(v in ("","correct","incorrect") for v in (human,suggested)), "Invalid verdict")
    if result == "pending":
        return human or result, human or suggested or result
    return result, result


def rate(n,d):
    return f"{n}/{d} ({100*n/d:.1f}%)" if d else "unknown"


def metrics(rows):
    done = [r for r in rows if r["status"] in ("answered","no_evidence")]
    scored = [r for r in rows if r["status"] not in ("not_run","uncertain")]
    yes = [r for r in scored if r["answerable"]]
    no = [r for r in scored if not r["answerable"]]
    answered = [r for r in done if r["status"]=="answered"]

    def bounds(group):
        c = Counter(r["confirmed"] for r in group)
        return " to ".join(dict.fromkeys(rate(n,len(group)) for n in
                                         (c["correct"],c["correct"]+c["pending"])))

    return dict(completed=rate(len(done),len(rows)), scored=len(scored), overall=bounds(scored),
                provisional=rate(sum(r["provisional"]=="correct" for r in scored),len(scored)),
                answerable=bounds(yes), coverage=rate(len(answered),len(scored)),
                provenance=rate(sum(r["valid"] for r in answered),len(answered)),
                provisional_answerable=rate(sum(r["provisional"]=="correct" for r in yes),len(yes)),
                provisional_precision=rate(sum(r["provisional"]=="correct" for r in answered),len(answered)),
                precision=bounds(answered),
                abstain=rate(sum(r["status"]=="no_evidence" for r in no),len(no)),
                false_abstain=rate(sum(r["status"]=="no_evidence" for r in yes),len(yes)),
                unsupported=rate(sum(r["status"]=="answered" for r in no),len(no)),
                errors=sum(r["status"]=="error" for r in rows))


def performance(predictions):
    attempts = [a for r in predictions.values() for a in r["attempts"]]
    calls = [a for a in attempts if a.get("requests")]
    complete = [r for r in predictions.values() if r["status"] in ("answered","no_evidence")]
    usage = [a["tokens"] for a in calls if "totalTokenCount" in a["tokens"]]
    tokens = Counter()
    for u in usage:
        tokens.update(u)
    # Include rejected generations in operating cost. Also isolate delivered requests.
    total = estimate(attempts, len(complete))
    subtotal = estimate([r["attempts"][-1] for r in complete], len(complete))
    return dict(successful_only=subtotal, requests=len(calls), uncertain=sum(a["status"]=="uncertain" for a in attempts),
                failures=dict(Counter(a["error"] for a in attempts if a.get("error"))),
                provider_ms=latency([a["provider_ms"] for a in calls]),
                pipeline_ms=latency([a["pipeline_ms"] for a in calls]),
                usage_reports=len(usage), reported_tokens=dict(tokens),
                **total)


def estimate(attempts, denominator):
    unknown = dict(tokens_per_completed=None, hypothetical_usd={str(n):None for n in (1,100,1000)})
    if not denominator:
        return unknown
    tokens = Counter()
    for a in attempts:
        u = a.get("tokens",{})
        if not {"promptTokenCount","candidatesTokenCount","totalTokenCount"} <= u.keys():
            return unknown
        tokens.update(u)
    prompt = tokens["promptTokenCount"]
    cached = tokens["cachedContentTokenCount"]
    output = tokens["candidatesTokenCount"] + tokens["thoughtsTokenCount"]
    if prompt+output != tokens["totalTokenCount"] or tokens["toolUsePromptTokenCount"]:
        return unknown
    unit = ((prompt-cached)*.30 + cached*.03 + output*2.50)/1e6/denominator
    return dict(tokens_per_completed=tokens["totalTokenCount"]/denominator,
                hypothetical_usd={str(n):unit*n for n in (1,100,1000)})


def compare():
    predictions = read(OUT/"snapshot.json")["predictions"]
    key = DATA/"answer_key.json"
    check(sha256(key.read_bytes()).hexdigest()==read(REFERENCE)["key_sha256"], "Changed key")
    gold = unique(read(key))
    old = unique(read(REFERENCE)["runs"]["D"]["predictions"])
    history = csv_rows(REFERENCE.parent/"review.csv")
    approvals = {(r["arm"],r["id"]):r["verdict"] for r in csv_rows(OUT/"approved.csv")}
    eligible = {(r["arm"],r["id"]) for r in history if r["result"]=="pending"}
    d = unique([r for r in history if r["arm"]=="D"])
    notes = unique(csv_rows(OUT/"judgments.csv"))
    check(set(notes)<=set(predictions)<=set(gold), "Unknown ID")
    rows = []
    for i,g in gold.items():
        r = predictions.get(i,dict(status="not_run"))
        note = notes.get(i,{})
        confirmed, provisional = judge(g,r,old[i]["ranked"],note)
        automatic, _ = judge(g,r,old[i]["ranked"],{})
        if automatic=="pending":
            eligible.add(("E",i))
            confirmed = approvals.get(("E",i),confirmed)
        previous = approvals.get(("D",i),d[i]["result"])
        change = "unresolved"
        decision = "incorrect" if provisional=="error" else provisional
        if previous in ("correct","incorrect") and decision in ("correct","incorrect"):
            change = ("same" if previous==decision else
                      "improved" if decision=="correct" else "regressed")
        rows.append(dict(id=i,document=g["document"],type=g["type"],answerable=g["answerable"],
                         D=previous,automatic=automatic,status=r["status"],valid=bool(r.get("evidence")),confirmed=confirmed,
                         provisional=provisional,provisional_change=change))
    check(approvals.keys()<=eligible and set(approvals.values())<={"correct","incorrect"},
          "Approval must target a pending verdict")
    for r in history:
        r["result"] = approvals.get((r["arm"],r["id"]),r["result"])
    write_csv(OUT/"paired.csv",rows)
    # Compare on the identical attempted IDs even when quota interrupts a run.
    # A failed generation stays in the denominator. Also show all delivered pairs.
    paired = []
    for basis in ("attempted","delivered"):
        subset = [r for r in rows if r["status"] in ("answered","no_evidence")
                  or (basis=="attempted" and r["status"]=="error")]
        ids = {r["id"] for r in subset}
        for arm in "ABCDE":
            if arm=="E":
                selected = subset
            else:
                selected = [dict(status="answered" if r["answered"]=="True" else "no_evidence",
                                 valid=r["valid"]=="True",answerable=r["answerable"]=="True",confirmed=r["result"],
                                 provisional=r["result"]) for r in history
                            if r["arm"]==arm and r["id"] in ids]
            m = metrics(selected)
            # Historical results have no AI judgments. Leave those columns empty.
            if arm!="E":
                m.update(provisional="",provisional_precision="",provisional_answerable="")
            paired.append(dict(basis=basis,arm=arm,**m))
    write_csv(OUT/"matched.csv",paired)
    pending = [dict(arm=r["arm"],id=r["id"],reference="selection_results/review.csv")
               for r in history if r["result"]=="pending"]
    pending += [dict(arm="E",id=r["id"],reference="snapshot.json and judgments.csv")
                for r in rows if r["confirmed"]=="pending"]
    for item in pending:
        i = item["id"]
        g = gold[i]
        if item["arm"]=="E":
            prediction = predictions[i]
            answer = prediction["answer"]
            evidence = " | ".join(f"p{e['page_number']} {e['quote']}" for e in prediction["evidence"])
        else:
            prior = next(r for r in history if r["arm"]==item["arm"] and r["id"]==i)
            answer = prior["quote"]
            evidence = "p"+prior["page"]
        item.update(document=g["document"],question=g["question"],expected=g["expected_answer"],
                    answer=answer,evidence=evidence)
    with (OUT/"pending.csv").open("w",encoding="utf-8-sig",newline="") as f:
        writer = csv.DictWriter(f,fieldnames=[
            "arm","id","reference","document","question","expected","answer","evidence"])
        writer.writeheader()
        writer.writerows(pending)
    groups = [dict(group="all",**metrics(rows))]
    for key in ("document","type"):
        for name in sorted({r[key] for r in rows}):
            groups.append(dict(group=name,**metrics([r for r in rows if r[key]==name])))
    write_csv(OUT/"metrics.csv",groups)
    save(OUT/"performance.json",performance(predictions))
    print(groups[0],Counter(r["provisional_change"] for r in rows))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--export",type=Path)
    args = parser.parse_args()
    if args.export:
        export(args.export)
    compare()
