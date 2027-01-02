"""Offline payload comparison. No model or network required."""
import argparse
from collections import Counter
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import resource
from time import perf_counter
from unittest.mock import patch

import catalog
import gemini
from ingest import Page
from evaluation.rag_reliability import frozen_cases
from evaluation.multidomain_mini_v1.run import ingest
from tests.english_fixture import envelope

FILL = "Ordinary inventory note. All returned boxes go into storage.\r\n" * 86
FIRST = "Before draining the reactor, isolate the steam feed."
LAST = "After draining the reactor, the shift lead must inspect the seals."
TABLE = "Unit: milligrams per litre\r\nValve R17 | strictly above 12.50 | alarm\r\nAt equality, do not trigger."
THAI = "เฉพาะเมื่อไฟสำรองทำงาน\nให้เดินเครื่องสูบน้ำที่แรงดันไม่เกิน ๓๕ กิโลปาสกาล\nยกเว้นกรณีท่อรั่วให้หยุดทันที"
NAME = "The Café annex opens at 08:15 on weekdays."
LATE = "The replacement filter code is ZT-6049."
CONTROLS = [
    ("late", FILL + LATE, "What is the replacement filter code?", [LATE]),
    ("procedure", FIRST + "\n" + FILL + LAST, "What happens before and after draining the reactor?", [FIRST, LAST]),
    ("table", FILL + TABLE + "\r\n" + FILL, "When does valve R17 trigger an alarm and in what units?", [TABLE]),
    ("thai", FILL + THAI, "เครื่องสูบน้ำทำงานที่แรงดันเท่าไร มีข้อยกเว้นอย่างไร", [THAI]),
    ("unicode", FILL + NAME, "When does the Café annex open?", [NAME]),
    ("two-late", FILL + THAI + "\n" + FILL + LATE, "แรงดันเครื่องสูบน้ำ and replacement filter code?", [THAI, LATE]),
    ("early", LATE + "\n" + FILL, "What is the replacement filter code?", [LATE]),
    ("absent", FILL + NAME, "How much does entry to the annex cost?", []),
]


def snapshot(pages):
    return catalog.index("dev.pdf", json.dumps(pages).encode(),
                         [Page(i, t) for i, t in enumerate(pages, 1)])


def frozen_module(path, expected):
    if sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError("Development fixture hash mismatch")
    spec = importlib.util.spec_from_file_location("dev", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def cases(path, diagnostic):
    for name, body, question, gold in CONTROLS:
        yield "windows", name, snapshot(["Title", "", body]), question, [(3, q) for q in gold]
    sample = frozen_cases()
    docs, _ = ingest(sample)
    for c in sample:
        yield ("sample", c["id"], docs[c["document_id"]], c["question"],
               [(e["page"], e["quote"]) for e in c["evidence"]])
    if diagnostic:
        module = frozen_module(diagnostic, "bf2bda25e2daebed9adfe9e9f549ef224bbebd07f116c9ee6c5163fdf8ce3c64")
        for pages, checks in module.uploads():
            for name, q, gold in checks:
                yield "diagnostic", name, snapshot(pages), q, gold
    if path:
        module = frozen_module(path, "fdc41f644d7233f8a533ea15debfc53249b252b3e3c78f19f89646d639f1221e")
        documents, queries = module.material()
        for c in queries:
            pages = documents[c.id.split("-")[0]]["pages"]
            yield "multilingual", c.id, snapshot(pages), c.question, c.gold


def observe(group, name, doc, question, gold, spans):
    source = {r.page.page_number: r.page.text for r in doc.records}
    assert all(q in source[p] for p, q in gold)
    audit, pieces = {}, []

    def echo(body, **kwargs):
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        assert data["question"] == question
        for c in data["candidates"]:
            p = audit["context"]["pages"][int(c["candidate_id"])-1]
            assert c.get("page", p) == p
            parts = c["spans"] if spans else [c]
            pieces.extend((p, part["text"]) for part in parts)
        first = data["candidates"][0]
        if spans:
            return envelope(dict(status="answered", answer="echo", document_scope=data["document_scope"],
                                 claims=[dict(evidence_ids=[first["spans"][0]["id"]])]))
        return envelope(dict(status="answered", answer="echo", evidence=[
            dict(candidate_id=first["candidate_id"], quote=first["text"][:80])]))

    with patch.object(gemini, "post", side_effect=echo) as transport:
        start = perf_counter()
        result = gemini.ask(question, doc, public=True, consent=True, audit=audit, fallback_pages=group!="sample")
        elapsed = round((perf_counter()-start)*1000, 3)
    assert transport.call_count <= 1 and all(t in source[p] for p, t in pieces)
    if transport.call_count:
        assert result["status"] == "answered"
        for e in result["evidence"]:
            assert e["source_filename"] == doc.filename
            assert any(e["page_number"] == p and e["quote"] in t for p, t in pieces)
    else:
        assert result["status"] == "no_evidence"
    chars = Counter()
    for p, t in pieces:
        chars[p] += len(t)
    assert max(chars.values(), default=0) <= 4000 and sum(chars.values()) <= 12000
    context = audit.get("context", {})
    pages = context.get("selected_pages", context.get("pages", []))
    return dict(group=group, id=name, pages=pages, chars=sum(chars.values()), calls=transport.call_count,
                ms=elapsed, present=[any(p == n and q in t for n, t in pieces) for p, q in gold],
                missing_pages=[p for p, _ in gold if p not in pages])


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--multilingual", type=Path)
    cli.add_argument("--diagnostic", type=Path)
    cli.add_argument("--windows", action="store_true")
    cli.add_argument("--span", action="store_true")
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    with patch.dict(os.environ, dict(ASKSARN_PUBLIC_GEMINI="1", ASKSARN_ALLOW_CLOUD="1",
                    GEMINI_API_KEY="mock-only", ASKSARN_PUBLIC_GEMINI_EVIDENCE_WINDOWS=str(int(args.windows)),
                    ASKSARN_PUBLIC_GEMINI_SPAN_IDS=str(int(args.span))), clear=True), \
            patch.object(gemini, "HTTPSConnection", side_effect=AssertionError("offline only")):
        rows = [observe(*c, args.span) for c in cases(args.multilingual, args.diagnostic)]
    with args.out.open("x") as f:
        json.dump(dict(windows=args.windows, span=args.span, peak_mib=resource.getrusage(
            resource.RUSAGE_SELF).ru_maxrss / 1024, rows=rows), f)


if __name__ == "__main__":
    main()
