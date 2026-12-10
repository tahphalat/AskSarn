"""One frozen comparison of V0 and V1 on the Thai development challenge."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from math import ceil
from random import Random
from statistics import median

from eval.replay_verifier import REPLAY_OUTPUT, STRICT_VERIFIER, verify
from eval.run_document_holdout import FOLDER, OUTPUT, TIMEOUT, model_metadata
from llm_answer import _VERIFY_QUOTE
from ollama_client import OllamaClient


CASES = FOLDER.parent / "verifier_challenge_cases.json"
MANIFEST = FOLDER.parent / "verifier_challenge_frozen.json"
RESULTS = FOLDER.parent / "verifier_challenge_results.json"
SEED = 17


def diagnostic_cases():
    rows = json.loads(CASES.read_bytes())
    if (
        len(rows) != 18
        or len({row["id"] for row in rows}) != 18
        or Counter(row["gold"] for row in rows) != {"SUPPORTED": 10, "INSUFFICIENT": 4, "INCOMPLETE": 4}
    ):
        raise ValueError("Expected the frozen 18-case diagnostic set")
    return [
        {
            "id": row["id"],
            "kind": row["kind"],
            "gold": row["gold"],
            "explicit_negative": row["explicit_negative"],
            "payload": {
                "question": row["question"],
                "source_filename": "synthetic-policy.pdf",
                "page_text": row["quote"],
                "quote": row["quote"],
            },
        }
        for row in rows
    ]


def dh04_cases(replay, original):
    frozen = next(row for row in replay["cases"] if row["id"] == "dh04")
    gold = next(row for row in original["cases"] if row["id"] == "dh04")["gold_evidence"]
    payload = frozen["reconstructed_payload"]
    page = payload["page_text"]
    citation = frozen["citation"]
    if any(
        (entry["source_filename"], entry["page_number"])
        != (citation["source_filename"], citation["page_number"])
        for entry in gold
    ):
        raise ValueError("The complete dh04 span must be on the original cited page")
    spans = [(page.index(entry["evidence_quote"]), entry["evidence_quote"]) for entry in gold]
    start = min(offset for offset, _ in spans)
    end = max(offset + len(quote) for offset, quote in spans)
    return [
        {"id": "dh04-partial", "gold": "INCOMPLETE", "payload": payload},
        {"id": "dh04-complete", "gold": "SUPPORTED", "payload": {**payload, "quote": page[start:end]}},
    ]


def compare(items, client):
    results = []
    for index, item in enumerate(items):
        order = ("V0", "V1") if index % 2 == 0 else ("V1", "V0")
        verdicts = {
            name: verify(client, item["payload"], strict=(name == "V1"))
            for name in order
        }
        results.append({**item, "order": order, **verdicts})
    return results


def score(rows, variant):
    times = sorted(row[variant]["latency_ms"] for row in rows if row[variant]["latency_ms"] is not None)
    return {
        "unsupported_accepted": [row["id"] for row in rows if row["gold"] == "INSUFFICIENT" and row[variant]["verdict"] == "SUPPORTED"],
        "incomplete_accepted": [row["id"] for row in rows if row["gold"] == "INCOMPLETE" and row[variant]["verdict"] == "SUPPORTED"],
        "false_rejections": [row["id"] for row in rows if row["gold"] == "SUPPORTED" and row[variant]["verdict"] in ("INSUFFICIENT", "INCOMPLETE")],
        "explicit_negative_rejections": [row["id"] for row in rows if row["explicit_negative"] and row[variant]["verdict"] in ("INSUFFICIENT", "INCOMPLETE")],
        "errors": {row["id"]: row[variant]["error"] for row in rows if row[variant]["error"]},
        "model_calls": len(times),
        "p50_verifier_ms": round(median(times), 2) if times else None,
        "p95_verifier_ms": times[ceil(len(times) * 0.95) - 1] if times else None,
    }


def main():
    if MANIFEST.exists() or RESULTS.exists():
        raise SystemExit("This diagnostic comparison already has frozen inputs or results")
    original = OUTPUT.read_bytes()
    replay = json.loads(REPLAY_OUTPUT.read_bytes())
    original_digest = sha256(original).hexdigest()
    if replay["original_results_sha256"] != original_digest or replay["strict_instruction"] != STRICT_VERIFIER:
        raise SystemExit("Original results or V1 prompt differ from the completed replay")
    metadata = model_metadata()
    if metadata != replay["model_settings"]:
        raise SystemExit("Model settings differ from the completed replay")
    challenge = diagnostic_cases()
    Random(SEED).shuffle(challenge)
    oracle = dh04_cases(replay, json.loads(original))
    with MANIFEST.open("x", encoding="utf-8") as output:
        json.dump({
            "model_settings": metadata,
            "prompts": {"V0": _VERIFY_QUOTE, "V1": STRICT_VERIFIER},
            "original_results_sha256": original_digest,
            "shuffle_seed": SEED,
            "dh04_verifier_only": oracle,
            "challenge": challenge,
        }, output, ensure_ascii=False, indent=2)
        output.write("\n")
    client = OllamaClient(timeout=TIMEOUT)
    oracle_rows = compare(oracle, client)
    rows = compare(challenge, client)
    with RESULTS.open("x", encoding="utf-8") as output:
        json.dump({
            "dh04_verifier_only": oracle_rows,
            "challenge": rows,
            "summary": {name: score(rows, name) for name in ("V0", "V1")},
        }, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(f"Saved 18 challenge comparisons and two dh04 comparisons to {RESULTS}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--independent-model", help="Exact tag of an installed local non-Gemma model")
    args = parser.parse_args()
    if args.independent_model:
        from eval.independent_verifier import run_independent

        try:
            run_independent(args.independent_model)
        except (OSError, ValueError) as error:
            parser.exit(1, f"{error}\n")
    else:
        main()
