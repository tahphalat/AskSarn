"""Offline comparison of actual public Gemini payloads on the frozen development set."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import platform
import json
import os
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import gemini
from evaluation.multidomain_mini_v1 import run


def frozen_cases():
    # Windows checkout may use CRLF for the frozen JSON. Verify canonical LF
    # bytes against the original manifest without rewriting any input.
    for line in (run.DATA / "manifest.sha256").read_text().splitlines():
        digest, name = line.split()
        data = (run.DATA / name).read_bytes()
        if name == "eval_cases.json":
            data = data.replace(b"\r\n", b"\n")
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"Frozen input differs: {name}")
        if name.endswith(".pdf"):
            original = run.DATA.parents[1] / "new_documents" / Path(name).name
            if sha256(original.read_bytes()).hexdigest() != digest:
                raise ValueError(f"Original PDF differs: {name}")
    return json.loads((run.DATA / "eval_cases.json").read_text(encoding="utf8"))


def probe(case, doc, limit):
    original = gemini.retrieve
    ranked, sent = [], []
    scoped = False
    retrieval_ms = 0
    preparation_ms = 0
    calls = 0
    started = perf_counter()

    def observe(question, records, *, min_score):
        nonlocal scoped, retrieval_ms
        scoped = records is doc.records and all(r.source_filename == doc.filename for r in records)
        tick = perf_counter()
        hits = original(question, records, min_score=min_score)
        retrieval_ms = (perf_counter() - tick) * 1000
        ranked.extend(hits)
        return hits

    def capture(body, **kwargs):
        nonlocal calls, preparation_ms
        preparation_ms = (perf_counter() - started) * 1000
        calls += 1
        sent.extend(json.loads(body["contents"][0]["parts"][0]["text"])["candidates"])
        return 200, run.MOCK_REPLY

    with patch.dict(os.environ, ASKSARN_PUBLIC_CONTEXT_PAGES=str(limit)), \
         patch.object(gemini, "retrieve", observe), patch.object(gemini, "post", capture):
        result = gemini.ask(case["question"], doc, consent=True, public=True)
    assert result["status"] == "no_evidence" and calls == 1
    context = {}
    for index, (item, hit) in enumerate(zip(sent, ranked), 1):
        assert item["candidate_id"] == str(index) and hit.text.startswith(item["text"])
        context[hit.page_number] = item["text"]
    assert len(context) == len(sent) <= limit and sum(map(len, context.values())) <= 12000
    top = {hit.page_number: hit.text for hit in ranked[:3]}
    positions = {hit.page_number: i for i, hit in enumerate(ranked, 1)}
    row = dict(id=case["id"], document_id=case["document_id"],
               scope_ok=scoped and all(h.source_filename == doc.filename for h in ranked),
               retrieval_ms=round(retrieval_ms, 4), preparation_ms=round(preparation_ms, 4),
               context_chars_by_page={p: len(t) for p, t in context.items()},
               chars_removed=sum(len(h.text)-len(context[h.page_number]) for h in ranked if h.page_number in context),
               mocked_calls=calls, live_calls=0)
    if case["evidence"]:
        evidence = [dict(page=e["page"], rank=positions.get(e["page"]),
                         in_top3=e["quote"] in top.get(e["page"], ""),
                         in_context=e["quote"] in context.get(e["page"], ""))
                    for e in case["evidence"]]
        row.update(evidence=evidence, top1=any(e["rank"] == 1 and e["in_top3"] for e in evidence),
                   hit_at_3=any(e["in_top3"] for e in evidence),
                   recall_at_3=len(set(case["pages"]) & top.keys()) / len(case["pages"]),
                   all_required=all(e["in_top3"] for e in evidence),
                   all_in_context=all(e["in_context"] for e in evidence))
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Use a fresh output file")
    cases = frozen_cases()
    docs, _ = run.ingest(cases)
    variants = {}
    with patch.dict(os.environ, ASKSARN_PUBLIC_GEMINI="1", ASKSARN_ALLOW_CLOUD="1",
                    GEMINI_MODEL=gemini.DEFAULT, GEMINI_API_KEY="offline-placeholder"), \
         patch.object(gemini, "HTTPSConnection", side_effect=AssertionError("Network disabled")):
        for limit in (3, 5, 7):
            rows = [probe(case, docs[case["document_id"]], limit) for case in cases]
            summary = run.summarize(rows)
            summary.update(preparation_ms=run.latency([r["preparation_ms"] for r in rows]),
                           context_chars=sum(sum(r["context_chars_by_page"].values()) for r in rows),
                           mocked_calls=sum(r["mocked_calls"] for r in rows), live_calls=0)
            variants[str(limit)] = dict(summary=summary, cases=rows)
    baseline = variants["3"]["cases"]
    for variant in variants.values():
        for old, new in zip(baseline, variant["cases"]):
            before = old.get("evidence", [])
            after = new.get("evidence", [])
            new["gained_spans"] = [i+1 for i,(a,b) in enumerate(zip(before,after)) if not a["in_context"] and b["in_context"]]
            new["lost_spans"] = [i+1 for i,(a,b) in enumerate(zip(before,after)) if a["in_context"] and not b["in_context"]]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(dict(
        model=gemini.DEFAULT, python=platform.python_version(), pypdf=version("pypdf"),
        phase1_base="fd7bb2bcf65573282048fd5cf0e0d35adca4d2f8",
        engine_sha256=sha256(Path(gemini.__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        manifest_sha256=sha256((run.DATA / "manifest.sha256").read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        variants=variants), indent=2), encoding="utf8")
    print(json.dumps({k:v["summary"] for k,v in variants.items()}, indent=2))


if __name__ == "__main__":
    main()
