"""Offline private-upload dev v1. Run from repository root."""
import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient
from pypdf import PdfReader

import answer
import app
from ingest import read_pdf
from fastapi import HTTPException
from private_upload import parse
from evaluation.score import norm, report

DATA = Path(__file__).parent / "private_upload_dev"
PAIR = ["ป่วยกี่วันถึงต้องใช้ใบรับรองแพทย์",
        "เมื่อป่วยติดต่อกันตั้งแต่กี่วันทำงาน ให้แนบใบรับรองแพทย์"]


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def unique(rows):
    rows = list(rows)  # CSV review resumes supply a one-pass DictReader.
    result = {r["id"]: r for r in rows}
    check(len(result) == len(rows) and all(result), "duplicate or empty ID")
    return result


def questions(root):
    rows = read(root / "questions.json")
    unique(rows)
    for q in rows:
        check(set(q) == {"id", "document", "question"} and q["question"].strip()
              and Path(q["document"]).name == q["document"], "unexpected prediction input")
    return rows


def hashes(root, rows):
    paths = ["questions.json"] + sorted({"pdf/" + q["document"] for q in rows})
    return {p: sha256((root / p).read_bytes()).hexdigest() for p in paths}


def validate(root):
    rows = questions(root)
    gold = unique(read(root / "answer_key.json"))
    check(set(unique(rows)) == set(gold), "ID mismatch")
    counts = Counter(g["type"] for g in gold.values())
    check(counts == dict(direct=24, paraphrase=12, multi_fact=6, unanswerable=18), counts)
    names = {q["document"] for q in rows}
    check(len(names) == 6 and names == {p.name for p in (root/"pdf").glob("*.pdf")}, "PDF mismatch")
    pages, issues = {}, []
    for name in names:
        path = root/"pdf"/name
        raw = read_pdf(path)
        pages[name] = ({p.page_number:p.text for p in raw},len(raw))
        for p in raw:
            if chr(0) in p.text:
                issues.append(f"{name} page {p.page_number}: NUL")
        try:
            doc = parse(name, path.read_bytes())
            issues.extend(name + ": " + w for w in doc.warnings)
        except HTTPException as exc:
            issues.append(f"{name}: private ingestion rejected ({exc.status_code})")
    for q in rows:
        g = gold[q["id"]]
        facts = g["evidence"]
        check(all(g[k] == v for k, v in q.items()) and g["answerable"] is bool(facts)
              and bool(facts) == (g["type"] != "unanswerable") and g["expected_answer"].strip()
              and set(g["pages"]) == {f["page"] for f in facts}, q["id"])
        texts, n = pages[q["document"]]
        for f in facts:
            p, quote = f["page"], f["quote"]
            check(1 <= p <= n and quote.strip(), q["id"])
            if quote not in texts.get(p, ""):
                kind = "normalized only" if norm(quote) in norm(texts.get(p, "")) else "missing"
                issues.append(f"{q['id']} page {p}: {kind}")
    print(counts, issues)
    return issues


def ms(start):
    return round((perf_counter()-start)*1000, 4)


def predict_one(client, path, q):
    row = dict(q, ranked=[])
    original = answer.retrieve

    def observe(*args, **kwargs):
        t = perf_counter()
        hits = original(*args, **kwargs)
        row["retrieval_ms"] = ms(t)
        row["ranked"] = [asdict(h) for h in hits]
        return hits

    try:
        with patch.object(answer, "retrieve", observe):
            t = perf_counter()
            response = client.post(path, json={"question": q["question"]})
            row["ms"] = ms(t)
        response.raise_for_status()
        data = response.json()
        row.update(answer=data["answer"], citation=data["citation"])
        check("retrieval_ms" in row, "missing ranking")
    except Exception as exc:
        row["error"] = type(exc).__name__
    return row


def predict(root, rows, *, strategy="rules"):
    docs, predictions, diagnostic = {}, [], []
    with patch.dict(os.environ, ASKSARN_PRIVATE="1", RENDER="", ASKSARN_ANSWER=strategy,
                    ASKSARN_ANSWER_STRATEGY=strategy, ASKSARN_ALLOW_CLOUD='0'):
        for name in sorted({q["document"] for q in rows}):
            group = [q for q in rows if q["document"] == name]
            extra = [dict(id=f"extra{i}", document=name, question=s)
                     for i, s in enumerate(PAIR)] if name == "leave.pdf" else []
            file = root/"pdf"/name
            info = docs[name] = dict(total=len(PdfReader(file).pages), pages={})
            with TestClient(app.app, base_url="http://127.0.0.1", client=("127.0.0.1", 1234),
                            headers={"X-AskSarn": "local"}) as client:
                client.get("/private").raise_for_status()
                t = perf_counter()
                try:
                    response = client.post("/private/files", content=file.read_bytes(),
                        headers={"Content-Type": "application/pdf", "X-Filename": name})
                except Exception as exc:
                    info.update(ms=ms(t), error=type(exc).__name__)
                    predictions.extend(dict(q,error="ingestion",ranked=[]) for q in group)
                    diagnostic.extend(dict(q,error="ingestion",ranked=[]) for q in extra)
                    continue
                info["ms"] = ms(t)
                if not response.is_success:
                    info["error"] = response.status_code
                    predictions.extend(dict(q, error="ingestion", ranked=[]) for q in group)
                    diagnostic.extend(dict(q, error="ingestion", ranked=[]) for q in extra)
                    continue
                key = response.json()["id"]
                path = "/private/files/" + key
                try:
                    # Read only the actual searchable records, without a second extraction.
                    session = app.app.state.private.sessions[client.cookies["asksarn"]]
                    doc = session.docs[key]
                    info.update(pages={str(r.page.page_number): r.page.text for r in doc.records},
                                warnings=doc.warnings, pdf=path+"/"+doc.revision)
                    predictions.extend(predict_one(client, path, q) for q in group)
                    diagnostic.extend(predict_one(client, path, q) for q in extra)
                finally:
                    client.delete(path).raise_for_status()
                    check(client.get("/private/files").json() == [], "cleanup failed")
    return dict(documents=docs, predictions=predictions, diagnostic=diagnostic)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["all", "validate", "predict", "score"])
    parser.add_argument("--out", type=Path, default=Path("evaluation/runs/latest"))
    args = parser.parse_args()
    out = args.out
    rows = questions(DATA)
    inputs = hashes(DATA, rows)
    if args.stage in ("all", "validate"):
        issues = validate(DATA)
    if args.stage in ("all", "predict"):
        out.mkdir(parents=True, exist_ok=True)
        check(not (out/"predictions.json").exists() and not (out/"review.csv").exists(),
              "use a fresh --out directory")
        if args.stage == "all":
            save(out/"validation.json", issues)
        meta = dict(commit=subprocess.check_output(["git","rev-parse","HEAD"], text=True).strip(),
                    utc=datetime.now(timezone.utc).isoformat(), python=sys.version,
                    platform=platform.platform(), dataset="AskSarn-Selectable dev v1",
                    packages={p:version(p) for p in ["pypdf","fastapi","httpx","starlette"]},
                    config="PR4 defaults, min_score=0.25, one session per PDF, serial TestClient",
                    inputs=inputs)
        save(out/"predictions.json", dict(meta=meta, **predict(DATA, rows)))
    if args.stage in ("all", "score"):
        run = read(out/"predictions.json")
        check(inputs == run["meta"]["inputs"], "dataset changed")
        by_id = unique(rows)
        for prediction in run["predictions"]:
            check(all(prediction[k] == value for k,value in by_id[prediction["id"]].items()),
                  "prediction question or scope mismatch")
        key = DATA/"answer_key.json"
        gold = unique(read(key))
        check(unique(run["predictions"]).keys() == gold.keys(), "prediction IDs differ")
        check(all(all(gold[r["id"]][k] == v for k,v in r.items()) for r in rows), "key mismatch")
        checksum = sha256(key.read_bytes()).hexdigest()
        if (out/"metrics.json").exists():
            check(read(out/"metrics.json")["key_sha256"] == checksum, "answer key changed")
        report(out, run, gold, checksum)


if __name__ == "__main__":
    main()
