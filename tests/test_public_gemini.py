import json
from dataclasses import asdict
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import app
import gemini
import public_gemini
from answer import answer_question
from catalog import load

TRAVEL = load(app.DEMO_PDF)
TRAINING = load(app.TRAINING_PDF)
TRAINING_TEXTS = {record.page.text for record in TRAINING.records}


def envelope(value):
    candidate = {"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(value)}]}}
    return 200, json.dumps({"candidates": [candidate], "usageMetadata": {"totalTokenCount": 99}}).encode()


def answered_from_body(body, answer):
    data = json.loads(body["contents"][0]["parts"][0]["text"])
    item = data["candidates"][0]
    return envelope(
        dict(
            status="answered",
            answer=answer,
            evidence=[dict(candidate_id=item["candidate_id"], quote=item["text"])],
        )
    )


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    for key, value in dict(
        ASKSARN_PUBLIC_GEMINI="1",
        ASKSARN_ALLOW_CLOUD="1",
        GEMINI_API_KEY="mock-only",
        GEMINI_MODEL=gemini.DEFAULT,
        ASKSARN_PUBLIC_GEMINI_RPM="6",
        ASKSARN_PUBLIC_GEMINI_CONCURRENCY="2",
        ASKSARN_PUBLIC_GEMINI_MAX_CALLS="200",
    ).items():
        monkeypatch.setenv(key, value)
    mock = Mock()
    monkeypatch.setattr(gemini, "post", mock)
    return mock


@pytest.fixture
def client():
    with TestClient(app.app, base_url="http://127.0.0.1", client=("127.0.0.1", 1)) as test_client:
        yield test_client


def test_public_mode_is_off_by_default(monkeypatch):
    monkeypatch.delenv("ASKSARN_PUBLIC_GEMINI", raising=False)
    monkeypatch.setenv("ASKSARN_ANSWER_STRATEGY", "rules")
    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "0")
    with TestClient(app.app, base_url="http://127.0.0.1", client=("127.0.0.1", 1)) as test_client:
        assert test_client.get("/config").json() == {"public_gemini": False}
        legacy = test_client.post("/ask", json={"question": "ยื่นคำขอเบิกภายในกี่วัน"}).json()
        assert legacy["status"] == "answered"
        assert test_client.post("/ask", json={"question": "ยื่นคำขอเบิกภายในกี่วัน", "scope": "training"}).status_code == 422


def test_public_ready_requires_flag_and_key(transport, monkeypatch):
    assert public_gemini.ready() is True
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "0")
    assert public_gemini.ready() is False
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    assert public_gemini.ready() is False


def test_public_travel_answer_and_citation(transport, client):
    transport.side_effect = lambda body, **kwargs: answered_from_body(body, "ต้องขออนุมัติก่อนเดินทาง")
    response = client.post("/ask", json={"question": "ต้องขออนุมัติก่อนเดินทางหรือไม่", "scope": "travel"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "answered" and body["mode"] == "gemini"
    assert body["evidence"] and body["evidence"][0]["document_id"] == "travel"
    assert body["evidence"][0]["citation"].startswith("/documents/travel/")
    assert body["evidence"][0]["citation"].endswith("#page=" + str(body["evidence"][0]["page"]))
    transport.assert_called_once()


def test_public_training_scope_only_sends_training_candidates(transport, client):
    captured = {}

    def reply(body, **kwargs):
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        captured["candidates"] = data["candidates"]
        return answered_from_body(body, "ต้องขออนุมัติจากหัวหน้าทีมก่อนเดินทางไปอบรม")

    transport.side_effect = reply
    response = client.post(
        "/ask",
        json={"question": "ต้องขออนุมัติก่อนเดินทางไปอบรมหรือไม่", "scope": "training"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "gemini" and body["evidence"][0]["document_id"] == "training"
    assert all(item["text"] in TRAINING_TEXTS for item in captured["candidates"])


def test_public_unknown_scope_is_rejected(transport, client):
    response = client.post("/ask", json={"question": "ต้องขออนุมัติหรือไม่", "scope": "private"})
    assert response.status_code == 422
    transport.assert_not_called()


def test_public_retrieval_miss_skips_provider(transport, client):
    response = client.post("/ask", json={"question": "zzzzqqqq", "scope": "travel"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "no_evidence" and body["mode"] == "gemini"
    transport.assert_not_called()
    assert app.app.state.public_limiter.total == 0


def test_render_guard_and_unscoped_legacy_request(transport, client, monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("ASKSARN_ANSWER_STRATEGY", "gemini")
    assert gemini.configuration_error() == "cloud_disabled"
    assert client.get("/config").json() == {"public_gemini": True}
    legacy = client.post("/ask", json={"question": "ยื่นคำขอเบิกภายในกี่วัน"})
    assert legacy.json()["status"] == "answered"
    transport.assert_not_called()
    assert client.get("/private").status_code == 404


def test_public_request_limits(transport, client):
    assert client.post("/ask", json={"question": "ก" * 301, "scope": "travel"}).status_code == 422
    assert client.post("/ask", content=iter([b" " * 3000, b" " * 2000])).status_code == 413
    transport.assert_not_called()


def test_public_model_no_evidence(transport, client):
    transport.return_value = envelope(dict(status="no_evidence", answer="", evidence=[]))
    response = client.post("/ask", json={"question": "ต้องขออนุมัติก่อนเดินทางหรือไม่", "scope": "travel"})
    assert response.status_code == 200
    assert response.json()["status"] == "no_evidence"
    transport.assert_called_once()


@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError(),
        (429, b"busy", 45),
        (500, b"upstream"),
        envelope(dict(status="answered", answer="a", evidence=[dict(candidate_id="1", quote="invented")])),
        envelope(dict(status="answered", answer="a", evidence=[dict(candidate_id="999", quote="การเดินทาง")])),
    ],
)
def test_public_provider_failures_are_503_without_details(transport, client, failure):
    transport.side_effect = failure if isinstance(failure, BaseException) else None
    transport.return_value = None if isinstance(failure, BaseException) else failure
    response = client.post("/ask", json={"question": "ต้องขออนุมัติก่อนเดินทางหรือไม่", "scope": "travel"})
    assert response.status_code == 503
    assert "mock-only" not in response.text
    assert "invented" not in response.text


def test_public_rate_limit(transport, client, monkeypatch):
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI_RPM", "1")
    transport.return_value = envelope(dict(status="no_evidence", answer="", evidence=[]))
    payload = {"question": "ต้องขออนุมัติก่อนเดินทางหรือไม่", "scope": "travel"}
    assert client.post("/ask", json=payload).status_code == 200
    limited = client.post("/ask", json=payload, headers={"X-Forwarded-For": "192.0.2.1"})
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) >= 1


def test_public_concurrency_limit(transport, client, monkeypatch):
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI_CONCURRENCY", "1")
    limiter = app.app.state.public_limiter
    limiter.acquire("127.0.0.1")
    try:
        response = client.post("/ask", json={"question": "ต้องขออนุมัติก่อนเดินทางหรือไม่", "scope": "travel"})
        assert response.status_code == 429
    finally:
        limiter.release()
    transport.assert_not_called()


def test_public_call_budget(transport, client, monkeypatch):
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI_MAX_CALLS", "1")
    transport.return_value = envelope(dict(status="no_evidence", answer="", evidence=[]))
    payload = {"question": "ต้องขออนุมัติก่อนเดินทางหรือไม่", "scope": "travel"}
    assert client.post("/ask", json=payload).status_code == 200
    assert client.post("/ask", json=payload).status_code == 429


def test_public_legacy_travel_route_stays_rule_based_when_flag_off(monkeypatch):
    monkeypatch.delenv("ASKSARN_PUBLIC_GEMINI", raising=False)
    with TestClient(app.app, base_url="http://127.0.0.1", client=("127.0.0.1", 1)) as test_client:
        assert test_client.post("/ask", json={"question": "ยื่นคำขอเบิกภายในกี่วัน"}).json() == asdict(
            answer_question("ยื่นคำขอเบิกภายในกี่วัน", TRAVEL.records)
        )

# Use the original frozen questions without modifying their answer key.
MULTIDOMAIN = json.loads(
    (app.ROOT / "evaluation/multidomain_mini_v1/eval_cases.json").read_text(encoding="utf8")
)


@pytest.mark.parametrize("case", MULTIDOMAIN, ids=lambda case: case["id"])
def test_multidomain_candidates_and_citations(transport, client, case):
    scope = case["document_id"]
    doc = app.app.state.docs[scope]
    expected_texts = {record.page.text[:4000] for record in doc.records}
    other_texts = {
        record.page.text[:4000]
        for key, other in app.app.state.docs.items() if key != scope
        for record in other.records
    }

    def reply(body, **kwargs):
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        candidates = data["candidates"]
        assert candidates
        assert all(item["text"] in expected_texts - other_texts for item in candidates)
        if case["category"] == "direct":
            quote = case["evidence"][0]["quote"]
            item = next(candidate for candidate in candidates if quote in candidate["text"])
            return envelope(dict(status="answered", answer=case["expected_answer"],
                                 evidence=[dict(candidate_id=item["candidate_id"], quote=quote)]))
        return envelope(dict(status="no_evidence", answer="", evidence=[]))

    transport.side_effect = reply
    response = client.post("/ask", json={"question": case["question"], "scope": scope})
    assert response.status_code == 200
    result = response.json()
    transport.assert_called_once()
    if case["category"] == "direct":
        assert result["status"] == "answered"
        citation = result["evidence"][0]
        assert citation["document_id"] == scope
        assert citation["revision"] == doc.revision
        assert citation["page"] == case["pages"][0]
        assert citation["citation"] == f"/documents/{scope}/{doc.revision}#page={citation['page']}"
        assert client.get(citation["pdf"]).content == doc.data
    else:
        assert result["status"] == "no_evidence"
