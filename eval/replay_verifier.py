"""Seen-case verifier replay. This module never calls the answer generator."""

from hashlib import sha256
import json
from statistics import median
from time import perf_counter

from eval.run_document_holdout import FOLDER, OUTPUT, PDFS, TIMEOUT, model_metadata
from llm_answer import (
    LLMAnswer,
    _ask_model,
    _COPY_ACCEPTANCE_QUESTION,
    _DOCUMENT_FORM,
    _UNTRUSTED,
    _VERIFY_COPY_ACCEPTANCE,
    _VERIFY_QUOTE,
)
from ollama_client import OllamaClient
from retrieve import read_pdf_records


REPLAY_OUTPUT = FOLDER / "verifier_replay.json"
STRICT_VERIFIER = _UNTRUSTED + (
    "Judge the proposed quote against the original question as written. Check every "
    "requested part. Keep the exact actor, action or relationship, timing, conditions, "
    "and exceptions. Use the page to check policy context and qualifications, but "
    "never fill in a missing fact from elsewhere on the page. Ask whether materially "
    "different answers could still be consistent with the quote. A general rule for "
    "the ordinary situation is insufficient for a question about a different actor, "
    "an exception, or what happens under a later or changed condition. An explicit "
    "negative rule or prohibition can establish a negative answer. Silence cannot "
    "establish permission, prohibition, or the absence of an exception. "
    "Return SUPPORTED if the quote resolves every requested part. Return INCOMPLETE "
    "if it fully answers at least one separately requested part and leaves another "
    "unanswered. Return INSUFFICIENT if it does not establish any requested answer, "
    "even if it discusses the same topic. A missing qualifier within a single requested "
    "fact makes that fact unsupported. Return exactly one of "
    '{"verdict":"SUPPORTED"}, {"verdict":"INSUFFICIENT"}, or {"verdict":"INCOMPLETE"}.'
)


def verify(client, payload, *, strict):
    quote = payload["quote"]
    if not quote.strip() or quote not in payload["page_text"]:
        return {"verdict": None, "error": "invalid_model_output", "latency_ms": None}

    if strict:
        instruction = STRICT_VERIFIER
        verdicts = {label: label for label in ("SUPPORTED", "INSUFFICIENT", "INCOMPLETE")}
    else:
        instruction = _VERIFY_QUOTE
        verdicts = {"supported": "SUPPORTED", "unsupported": "INSUFFICIENT"}
        if _COPY_ACCEPTANCE_QUESTION.search(payload["question"]):
            if not _DOCUMENT_FORM.search(quote):
                return {"verdict": "INSUFFICIENT", "error": None, "latency_ms": None}
            instruction = _VERIFY_COPY_ACCEPTANCE

    started = perf_counter()
    result = _ask_model(client, instruction, payload)
    elapsed_ms = round((perf_counter() - started) * 1000, 2)
    verdict, error = None, None
    if isinstance(result, LLMAnswer):
        error = result.error
    else:
        value = result.get("verdict")
        if result.keys() == {"verdict"} and isinstance(value, str):
            verdict = verdicts.get(value)
        if verdict is None:
            error = "invalid_model_output"
    return {"verdict": verdict, "error": error, "latency_ms": elapsed_ms}


def main():
    original_bytes = OUTPUT.read_bytes()
    original = json.loads(original_bytes)
    metadata = model_metadata()
    for key in ("model", "digest", "ollama_version", "temperature", "format", "stream", "timeout_seconds"):
        if metadata[key] != original["metadata"][key]:
            raise SystemExit(f"Replay does not match original model settings: {key}")
    records = [record for path in PDFS for record in read_pdf_records(path)]
    pages = {(record.source_filename, record.page.page_number): record.page.text for record in records}
    rows = []
    skipped = []
    client = OllamaClient(timeout=TIMEOUT)
    with REPLAY_OUTPUT.open("x", encoding="utf-8") as output:
        for case in original["cases"]:
            answer = case["gemma"]
            if answer["status"] != "answered":
                skipped.append(case["id"])
                continue
            citation = answer["citation"]
            filename = citation["source_filename"]
            payload = {
                "question": answer["question"],
                "source_filename": filename,
                "page_text": pages[filename, citation["page_number"]],
                "quote": answer["quote"],
            }
            rows.append({
                "id": case["id"],
                "citation": citation,
                "reconstructed_payload": payload,
                "current": verify(client, payload, strict=False),
                "strict": verify(client, payload, strict=True),
            })
        medians = {}
        for name in ("current", "strict"):
            times = [row[name]["latency_ms"] for row in rows if row[name]["latency_ms"] is not None]
            medians[name] = round(median(times), 2) if times else None
        json.dump({
            "input_kind": "reconstructed_from_seen_run_and_cited_pdfs",
            "original_results_sha256": sha256(original_bytes).hexdigest(),
            "model_settings": metadata,
            "strict_instruction": STRICT_VERIFIER,
            "skipped_no_saved_quote": skipped,
            "median_verifier_latency_ms": medians,
            "cases": rows,
        }, output, indent=2, ensure_ascii=False)
        output.write("\n")
    print(f"Saved {len(rows)} replayed cases to {REPLAY_OUTPUT.relative_to(FOLDER.parent.parent)}")


if __name__ == "__main__":
    main()
