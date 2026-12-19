"""Run the frozen mini evaluation directly against the AskSarn engine."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import subprocess
from time import perf_counter, sleep
from unittest.mock import patch

from pypdf.errors import PyPdfError

import gemini
from catalog import load
from evaluation.run import check, read, save
from evaluation.score import latency

DATA = Path(__file__).resolve().parent
MOCK_REPLY = json.dumps({"candidates": [{
    "finishReason": "STOP",
    "content": {"parts": [{"text": '{"status":"no_evidence","answer":"","evidence":[]}'}]},
}]}).encode()


def frozen_inputs():
    manifest = DATA / "manifest.sha256"
    paths = ["eval_cases.json", *sorted(
        path.relative_to(DATA).as_posix() for path in (DATA / "documents").glob("*.pdf")
    )]
    expected = [(sha256((DATA / path).read_bytes()).hexdigest(), path) for path in paths]
    check([tuple(line.split()) for line in manifest.read_text().splitlines()] == expected,
          "Frozen inputs differ from manifest")
    return read(DATA / paths[0]), sha256(manifest.read_bytes()).hexdigest()


def ingest(cases):
    docs, stats = {}, {}
    for document_id, filename in sorted({(q["document_id"], q["filename"]) for q in cases}):
        try:
            doc = docs[document_id] = load(DATA / "documents" / filename)
        except (OSError, ValueError, PyPdfError) as error:
            stats[document_id] = dict(filename=filename, error=type(error).__name__)
            continue
        chars = {r.page.page_number: len(r.page.text) for r in doc.records}
        stats[document_id] = dict(filename=filename, sha256=doc.revision,
                                  physical_pages=len(chars) + len(doc.warnings),
                                  searchable_pages=len(chars), chars_by_page=chars,
                                  warnings=doc.warnings)
    return docs, stats


def probe(question, doc):
    original = gemini.retrieve
    ranked, sent = [], []
    retrieval_ms = None
    scoped_input = False

    def observe(query, records, *, min_score):
        nonlocal retrieval_ms, scoped_input
        scoped_input = records is doc.records and all(
            item.source_filename == doc.filename for item in records
        )
        start = perf_counter()
        hits = original(query, records, min_score=min_score)
        retrieval_ms = (perf_counter() - start) * 1000
        ranked.extend(hits)
        return hits

    def capture(body, **_):
        sent.extend(json.loads(body["contents"][0]["parts"][0]["text"])["candidates"])
        return 200, MOCK_REPLY

    with patch.object(gemini, "retrieve", observe), patch.object(gemini, "post", capture):
        result = gemini.ask(question, doc, consent=True, public=True)
    check(result["status"] == "no_evidence" and retrieval_ms is not None,
          "Offline context capture failed")
    check(len(sent) == min(3, len(ranked)), "Unexpected context size")
    context = {}
    for candidate, hit in zip(sent, ranked):
        check(candidate["candidate_id"] == str(len(context) + 1), "Unexpected candidate ID")
        check(hit.text.startswith(candidate["text"]), "Context differs from ranked page")
        context[hit.page_number] = candidate["text"]
    return ranked, context, scoped_input and all(
        hit.source_filename == doc.filename for hit in ranked
    ), round(retrieval_ms, 4)


def score(case, doc):
    ranked, context, scope_ok, retrieval_ms = ([], {}, False, None)
    if doc is not None:
        ranked, context, scope_ok, retrieval_ms = probe(case["question"], doc)
    positions = {hit.page_number: rank for rank, hit in enumerate(ranked, 1)
                 if hit.source_filename == case["filename"]}
    top = {hit.page_number: hit.text for hit in ranked[:3]
           if hit.source_filename == case["filename"]}
    row = dict(id=case["id"], document_id=case["document_id"], scope_ok=scope_ok,
               retrieval_ms=retrieval_ms, retrieved=[
                   dict(filename=hit.source_filename, page=hit.page_number, score=round(hit.score, 6))
                   for hit in ranked
               ], context_chars_by_page={p: len(text) for p, text in context.items()},
               chars_removed=sum(len(hit.text) - len(context[hit.page_number]) for hit in ranked[:3]))
    if doc is None:
        row["error"] = "ingestion"
    if not case["evidence"]:
        return row
    evidence = [dict(page=e["page"], rank=positions.get(e["page"]),
                     in_top3=e["quote"] in top.get(e["page"], ""),
                     in_context=e["page"] in top and e["quote"] in context.get(e["page"], ""))
                for e in case["evidence"]]
    return dict(row, evidence=evidence, required_pages=case["pages"],
                top1=any(e["rank"] == 1 and e["in_top3"] for e in evidence),
                hit_at_3=any(e["in_top3"] for e in evidence),
                recall_at_3=len(set(case["pages"]) & top.keys()) / len(case["pages"]),
                all_required=all(e["in_top3"] for e in evidence),
                all_in_context=all(e["in_context"] for e in evidence))


def summarize(rows):
    answerable = [row for row in rows if "evidence" in row]
    return dict(cases=len(rows), answerable=len(answerable),
                **{key: sum(row[key] for row in answerable)
                   for key in ("top1", "hit_at_3", "all_required", "all_in_context")},
                recall_at_3_macro=round(sum(row["recall_at_3"] for row in answerable) / len(answerable), 4),
                quotes_in_context=sum(e["in_context"] for row in answerable for e in row["evidence"]),
                required_quotes=sum(len(row["evidence"]) for row in answerable),
                scope_passes=sum(row["scope_ok"] for row in rows),
                context_empty=sum(not row["context_chars_by_page"] for row in rows),
                truncated_contexts=sum(row["chars_removed"] > 0 for row in rows),
                retrieval_ms=latency([row["retrieval_ms"] for row in rows]))


def configuration(manifest_sha256):
    return dict(commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                manifest_sha256=manifest_sha256, utc=datetime.now(timezone.utc).isoformat(),
                platform=platform.platform(), python=platform.python_version(),
                packages={name: version(name) for name in ("pypdf", "fastapi", "pydantic")},
                model=gemini.model(),
                prompt_version=gemini.VERSION, system_prompt=gemini.PUBLIC_PROMPT,
                generation=gemini.settings(), timeout_s=gemini.public_timeout(),
                mode="public Gemini profile, scoped document, direct engine",
                retrieval="positive character-trigram cosine overlap, top 3",
                context="first 4000 Python characters of each candidate page")


def live_run(out, cases, docs, config, cap):
    check(len(docs) == len({q["document_id"] for q in cases}), "Ingestion failed")
    planned = sum(bool(gemini.candidates(q["question"], docs[q["document_id"]].records))
                  for q in cases)
    check(0 < cap <= len(cases) and planned <= cap, "Explicit request budget required")
    check(not gemini.configuration_error(public=True), "Public Gemini is disabled or unconfigured")
    out.mkdir(parents=True)
    save(out / "config.json", dict(config, planned_requests=planned, max_requests=cap))
    pending_delay = 0
    for case in cases:
        sleep(pending_delay)
        audit = {}
        result = gemini.ask(case["question"], docs[case["document_id"]],
                            consent=True, public=True, audit=audit)
        save(out / (case["id"] + ".json"), dict(id=case["id"], **result, **audit))
        pending_delay = max(11, result["diagnostics"].get("retry_after_s", 0))
        print(case["id"], result["status"], result["diagnostics"]["error"], flush=True)
        if result["diagnostics"]["error"] in {"quota_exhausted", "access_denied", "missing_configuration"}:
            break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--live-synthetic", action="store_true")
    parser.add_argument("--max-requests", type=int)
    args = parser.parse_args()
    if args.out.exists() or (args.max_requests is not None) != args.live_synthetic:
        parser.error("Use a fresh output path and supply --max-requests only with --live-synthetic")
    cases, digest = frozen_inputs()
    docs, ingestion = ingest(cases)
    if args.live_synthetic:
        live_run(args.out, cases, docs, configuration(digest), args.max_requests)
        return
    with patch.dict(os.environ, ASKSARN_PUBLIC_GEMINI="1", ASKSARN_ALLOW_CLOUD="1",
                    ASKSARN_PUBLIC_GEMINI_TIMEOUT="12", GEMINI_MODEL=gemini.DEFAULT,
                    GEMINI_API_KEY="offline-placeholder"):
        rows = [score(q, docs.get(q["document_id"])) for q in cases]
        config = configuration(digest)
    summary = {key: summarize([row for row in rows if row["document_id"] == key])
               for key in ingestion}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    save(args.out, dict(configuration=config, transport="mock_capture_only", live_requests=0,
                        categories=Counter(q["category"] for q in cases),
                        ingestion=ingestion, summary=summary, overall=summarize(rows), cases=rows))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
