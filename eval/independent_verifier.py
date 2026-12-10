"""Run C once on the saved V1 inputs, without rerunning V0 or V1."""

from collections import Counter
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path

from eval.replay_verifier import STRICT_VERIFIER, verify
from eval.run_verifier_challenge import MANIFEST, RESULTS, score
from ollama_client import OllamaClient


C_RESULTS = RESULTS.with_name("verifier_independent_results.json")


def ollama_metadata():
    connection = HTTPConnection("127.0.0.1", 11434, timeout=5)
    try:
        responses = []
        for path in ("/api/tags", "/api/version"):
            connection.request("GET", path)
            response = connection.getresponse()
            if response.status != 200:
                raise OSError(f"Local Ollama {path} returned HTTP {response.status}")
            responses.append(json.loads(response.read()))
        tags, version = responses
        return tags["models"], version["version"]
    except (OSError, HTTPException, ValueError, KeyError, TypeError) as error:
        raise OSError(f"Could not read local Ollama model inventory: {error}") from error
    finally:
        connection.close()


def select_model(tag, installed, baseline):
    if tag == baseline["model"]:
        raise ValueError(f"{tag} is the baseline verifier. C requires an independent model.")
    model = next((model for model in installed if model.get("name") == tag), None)
    if model is None:
        names = ", ".join(model["name"] for model in installed) or "(none)"
        raise ValueError(f"Independent verifier {tag!r} is not installed on localhost. Installed: {names}")

    details = model.get("details") or {}
    family = details.get("family")
    families = [family, *(details.get("families") or ())]
    if model.get("digest") == baseline["digest"] or any(
        name and name.casefold().startswith("gemma") for name in families
    ):
        raise ValueError(f"{tag} is a Gemma-family model or baseline alias. C requires a different family.")
    if (
        model.get("remote_host") or model.get("remote_model")
        or tag.endswith(("-cloud", ":cloud")) or not model.get("size")
    ):
        raise ValueError(f"{tag} must be a locally installed model without remote inference.")
    if not family or not model.get("digest"):
        raise ValueError(f"Cannot confirm the family and digest of {tag}.")
    capabilities = model.get("capabilities")
    if capabilities is not None and "completion" not in capabilities:
        raise ValueError(f"{tag} is not a completion model.")
    return {"model": tag, "digest": model["digest"], "details": details}


def load_comparison(frozen, saved):
    if frozen["prompts"]["V1"] != STRICT_VERIFIER:
        raise ValueError("The current V1 prompt differs from the frozen prompt.")
    baseline = frozen["model_settings"]
    if (
        baseline["temperature"] != 0 or baseline["format"] != "json"
        or baseline["stream"] is not False
    ):
        raise ValueError("The local client does not match the frozen decoding settings.")

    cases = frozen["challenge"]
    prior = {row["id"]: row for row in saved["challenge"]}
    fields = ("id", "kind", "gold", "explicit_negative", "payload")
    if (
        len(cases) != 18 or len(prior) != 18
        or {row["id"] for row in cases} != prior.keys()
        or Counter(row["gold"] for row in cases) != {"SUPPORTED": 10, "INSUFFICIENT": 4, "INCOMPLETE": 4}
        or any(any(row[field] != prior[row["id"]][field] for field in fields) for row in cases)
    ):
        raise ValueError("Frozen cases differ from the saved V0/V1 comparison.")
    for row in cases:
        payload = row["payload"]
        if (
            payload.keys() != {"question", "source_filename", "page_text", "quote"}
            or not all(isinstance(value, str) for value in payload.values())
            or not payload["quote"].strip() or payload["quote"] not in payload["page_text"]
        ):
            raise ValueError(f"{row['id']}: invalid frozen verifier inputs.")
    return cases, prior


def compare_independent(cases, prior, client):
    output = []
    for case in cases:
        previous = prior[case["id"]]
        result = verify(client, case["payload"], strict=True)
        output.append({
            **case,
            "V0": previous["V0"],
            "V1": previous["V1"],
            "C": result,
            "flips": {
                name: previous[name]["verdict"] != result["verdict"]
                or previous[name]["error"] != result["error"]
                for name in ("V0", "V1")
            },
        })
    return output


def run_independent(
    tag: str, *, manifest: Path = MANIFEST, baseline_results: Path = RESULTS,
    output: Path = C_RESULTS,
):
    if output.exists():
        raise ValueError(f"Refusing to overwrite saved C results at {output}.")
    frozen_bytes = manifest.read_bytes()
    saved_bytes = baseline_results.read_bytes()
    frozen = json.loads(frozen_bytes)
    saved = json.loads(saved_bytes)
    cases, prior = load_comparison(frozen, saved)
    installed, version = ollama_metadata()
    baseline = frozen["model_settings"]
    model = select_model(tag, installed, baseline)
    client = OllamaClient(timeout=baseline["timeout_seconds"], model=model["model"])

    with output.open("x", encoding="utf-8") as report:
        rows = compare_independent(cases, prior, client)
        summary = {name: score(rows, name) for name in ("V0", "V1", "C")}
        c = summary["C"]
        single_fact_gate = (
            not c["unsupported_accepted"] and len(c["false_rejections"]) <= 1 and not c["errors"]
        )
        json.dump({
            "input_kind": "seen_frozen_thai_verifier_challenge",
            "frozen_manifest_sha256": sha256(frozen_bytes).hexdigest(),
            "saved_v0_v1_sha256": sha256(saved_bytes).hexdigest(),
            "model_settings": {
                **model,
                "ollama_version": version,
                **{key: baseline[key] for key in ("temperature", "stream", "format", "timeout_seconds")},
            },
            "comparability_notes": [
                "Same V1 prompt, payload, JSON verdict schema and explicit decoding settings.",
                "Model-specific tokenizer, chat template and implicit defaults can differ.",
                "V0 and V1 timings are saved from an earlier run, not measured alongside C.",
            ],
            "summary": summary,
            "single_fact_gate": single_fact_gate,
            "full_gate": single_fact_gate and not c["incomplete_accepted"],
            "cases": rows,
        }, report, ensure_ascii=False, indent=2)
        report.write("\n")
    print(f"Saved C-only replay and comparison to {output}")
