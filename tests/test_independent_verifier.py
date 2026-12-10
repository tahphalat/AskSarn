import json
from unittest.mock import Mock

import pytest

from eval import independent_verifier as experiment
from eval.replay_verifier import STRICT_VERIFIER


BASELINE = {"model": "gemma3:4b", "digest": "original-digest", "temperature": 0,
            "format": "json", "stream": False, "timeout_seconds": 120}
QWEN = {"name": "qwen3:4b-instruct-2507-q4_K_M", "digest": "independent-digest",
        "size": 1000, "details": {"family": "qwen3", "families": ["qwen3"]}}


def test_accepts_installed_local_model_with_a_different_family():
    result = experiment.select_model(QWEN["name"], [QWEN], BASELINE)
    assert result == {"model": QWEN["name"], "digest": QWEN["digest"], "details": QWEN["details"]}


@pytest.mark.parametrize("tag,installed,reason", [
    ("missing:4b", [QWEN], "not installed"),
    ("gemma3:4b", [], "baseline verifier"),
    (QWEN["name"], [{**QWEN, "digest": BASELINE["digest"]}], "baseline alias"),
    (QWEN["name"], [{**QWEN, "details": {"family": "gemma3"}}], "Gemma-family"),
    (QWEN["name"], [{**QWEN, "remote_host": "remote"}], "locally installed"),
    (QWEN["name"], [{**QWEN, "capabilities": ["embedding"]}], "not a completion model"),
    (QWEN["name"], [{**QWEN, "details": {}}], "Cannot confirm"),
])
def test_selection_rejects_unavailable_or_non_independent_models(tag, installed, reason):
    with pytest.raises(ValueError, match=reason):
        experiment.select_model(tag, installed, BASELINE)


def test_inventory_failure_does_not_fall_back_to_another_endpoint(monkeypatch):
    connection = Mock()
    connection.getresponse.return_value.status = 503
    constructor = Mock(return_value=connection)
    monkeypatch.setattr(experiment, "HTTPConnection", constructor)

    with pytest.raises(OSError, match="Local Ollama /api/tags returned HTTP 503"):
        experiment.ollama_metadata()

    constructor.assert_called_once_with("127.0.0.1", 11434, timeout=5)
    connection.request.assert_called_once_with("GET", "/api/tags")
    connection.close.assert_called_once()


@pytest.fixture
def frozen_files(tmp_path):
    payload = {
        "question": "อนุญาตให้มอบหมายหรือไม่?",
        "source_filename": "policy.pdf",
        "page_text": "ห้ามมอบหมาย",
        "quote": "ห้ามมอบหมาย",
    }
    labels = ["SUPPORTED"] * 10 + ["INSUFFICIENT"] * 4 + ["INCOMPLETE"] * 4
    cases = [
        {
            "id": f"case-{index}",
            "kind": "single" if label != "INCOMPLETE" else "multi",
            "gold": label,
            "explicit_negative": index == 0,
            "payload": payload,
        }
        for index, label in enumerate(labels)
    ]
    manifest = tmp_path / "frozen.json"
    baseline = tmp_path / "v0_v1.json"
    output = tmp_path / "c.json"
    manifest.write_text(json.dumps({
        "prompts": {"V1": STRICT_VERIFIER}, "model_settings": BASELINE, "challenge": cases,
    }), encoding="utf-8")
    baseline.write_text(json.dumps({"challenge": [
        {
            **case,
            "V0": {"verdict": "SUPPORTED", "error": None, "latency_ms": 10},
            "V1": {"verdict": case["gold"], "error": None, "latency_ms": 12},
        }
        for case in cases
    ]}), encoding="utf-8")
    return manifest, baseline, output, payload


def test_independent_run_preserves_baselines_and_records_errors(monkeypatch, frozen_files):
    manifest, baseline, output, frozen_payload = frozen_files
    originals = manifest.read_bytes(), baseline.read_bytes()
    monkeypatch.setattr(experiment, "ollama_metadata", lambda: ([QWEN], "test-version"))
    client = Mock(side_effect=[
        '{"verdict":[]}',
        TimeoutError(),
        *['{"verdict":"SUPPORTED"}'] * 16,
    ])
    constructor = Mock(return_value=client)
    monkeypatch.setattr(experiment, "OllamaClient", constructor)

    experiment.run_independent(QWEN["name"], manifest=manifest, baseline_results=baseline, output=output)

    constructor.assert_called_once_with(timeout=120, model=QWEN["name"])
    assert client.call_count == 18
    for call in client.call_args_list:
        prompt, request = call.args
        assert prompt == STRICT_VERIFIER
        assert json.loads(request) == frozen_payload
    result = json.loads(output.read_bytes())
    assert result["summary"]["C"]["errors"] == {
        "case-0": "invalid_model_output", "case-1": "model_error",
    }
    assert result["summary"]["C"]["model_calls"] == 18
    assert result["cases"][0]["flips"] == {"V0": True, "V1": True}
    assert result["single_fact_gate"] is False
    assert result["full_gate"] is False
    assert (manifest.read_bytes(), baseline.read_bytes()) == originals
    with pytest.raises(ValueError, match="Refusing to overwrite"):
        experiment.run_independent(QWEN["name"], manifest=manifest, baseline_results=baseline, output=output)
    assert client.call_count == 18


def test_missing_model_stops_before_inference_or_report(monkeypatch, frozen_files):
    manifest, baseline, output, _ = frozen_files
    monkeypatch.setattr(experiment, "ollama_metadata", lambda: ([], "test-version"))
    client = Mock()
    monkeypatch.setattr(experiment, "OllamaClient", client)

    with pytest.raises(ValueError, match="not installed"):
        experiment.run_independent(QWEN["name"], manifest=manifest, baseline_results=baseline, output=output)

    client.assert_not_called()
    assert not output.exists()


def test_mismatched_saved_payload_stops_before_model_inventory(monkeypatch, frozen_files):
    manifest, baseline, output, _ = frozen_files
    edited = json.loads(baseline.read_bytes())
    edited["challenge"][0]["payload"]["question"] = "A different question"
    baseline.write_text(json.dumps(edited), encoding="utf-8")
    inventory = Mock()
    monkeypatch.setattr(experiment, "ollama_metadata", inventory)

    with pytest.raises(ValueError, match="Frozen cases differ"):
        experiment.run_independent(QWEN["name"], manifest=manifest, baseline_results=baseline, output=output)

    inventory.assert_not_called()
    assert not output.exists()
