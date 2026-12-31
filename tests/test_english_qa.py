"""Offline contract tests. Responses are scripted, not model quality measurements."""
import json
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import app
import discovery
import gemini
from catalog import index
from ingest import Page
from retrieve import retrieve
from tests.english_fixture import PAGES, QUESTIONS, english_pdf, english_provider, envelope


@pytest.fixture
def client(monkeypatch, tmp_path):
    path = tmp_path / "lab.pdf"
    path.write_bytes(english_pdf())
    registry = app.document_registry()
    registry["lab"] = dict(path=path, name="Lab", description="Test", suggestions=[])
    monkeypatch.setattr(app, "document_registry", lambda: registry)
    monkeypatch.delenv("RENDER", raising=False)
    origin = "https://testserver"
    for key, value in dict(ASKSARN_UPLOAD_BETA="1", ASKSARN_UPLOAD_HOSTED="1",
                           ASKSARN_UPLOAD_ORIGIN=origin, ASKSARN_UPLOAD_CODE="offline",
                           ASKSARN_UPLOAD_REQUIRE_INVITE="1", ASKSARN_ALLOW_CLOUD="1",
                           ASKSARN_PUBLIC_GEMINI="1", GEMINI_API_KEY="offline-placeholder",
                           GEMINI_MODEL=gemini.DEFAULT, ASKSARN_PUBLIC_GEMINI_FULL_DOCUMENT="0",
                           ASKSARN_PUBLIC_GEMINI_SPAN_IDS="0", ASKSARN_PUBLIC_GEMINI_CLAIM_VERIFICATION="0").items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(gemini, "HTTPSConnection", Mock(side_effect=AssertionError("offline")))
    monkeypatch.setattr(gemini, "post", Mock(side_effect=english_provider))
    with TestClient(app.app, base_url=origin, headers={"Origin": origin, "X-AskSarn": "beta"}) as c:
        yield c


def test_native_pdf_rank_and_scope(client):
    doc = app.app.state.docs["lab"]
    assert [r.page.text for r in doc.records] == PAGES
    for n, question in enumerate(QUESTIONS[:2], 1):
        assert retrieve(question, doc.records, min_score=0)[0].page_number == n
        assert gemini.public_candidates(question, doc.records)[0].page_number == n
    hit = client.post("/search", json=dict(scope="lab", question=QUESTIONS[1])).json()["results"][0]
    assert hit["document_id"] == "lab" and hit["page"] == 2 and hit["excerpt"] == PAGES[1]
    assert client.get(hit["pdf"]).content == doc.data
    assert client.get("/documents/travel/" + doc.revision).status_code == 404
    gemini.post.assert_not_called()


@pytest.mark.parametrize("uploaded", [False, True])
def test_english_questions_and_discovery(client, uploaded):
    if uploaded:
        assert client.post("/upload-beta/session", json={"code": "offline"}).status_code == 200
        doc = client.post("/upload-beta/document", json=dict(name="lab.pdf", pages=PAGES)).json()
        assert client.get("/upload-beta/document").json()["document"]["english_help"]
        url = "/upload-beta/ask/" + doc["id"]
        scope = dict(revision=doc["revision"])
        assert client.post(url, json=dict(scope, question="Suggest questions")).status_code == 422
        assert client.post(url, json=dict(scope, question=QUESTIONS[0])).status_code == 422
        gemini.post.assert_not_called()
        scope["cloud_consent"] = True
    else:
        url, scope = "/ask", dict(scope="lab")
    for i, question in enumerate(QUESTIONS):
        result = client.post(url, json=dict(scope, question=question)).json()
        scope.pop("cloud_consent", None)
        if i == 2:
            assert result["status"] == "no_evidence" and not result["answer"] and not result["evidence"]
            continue
        assert result["status"] == "answered"
        assert ("14:30 on Thursday" if i == 0 else "IT Desk") in result["answer"]
        item, = result["evidence"]
        assert item["page"] == i + 1 and item["quote" if uploaded else "excerpt"] == PAGES[i]
        if not uploaded:
            assert item["document_id"] == "lab" and item["citation"].endswith(f"#page={i+1}")
    for question in ("What can I ask about this document?", "SUGGEST QUESTIONS!", "Help"):
        result = client.post(url, json=dict(scope, question=question)).json()
        assert result["mode"] == "discovery" and "Questions you can ask" in result["answer"]
        item, = result["suggestions"]
        assert item["question"] == QUESTIONS[0] and item["quote"] == PAGES[0] and item["page"] == 1
        assert item["document_id"] == (doc["id"] if uploaded else "lab")
    assert gemini.post.call_count == 4


def test_language_switch_does_not_reuse_wrong_suggestions(client):
    doc = app.app.state.docs["lab"]
    claim = dict(page=1, text="ส่งคำขอเมื่อไร", quote=PAGES[0])
    gemini.post.return_value = envelope(dict(overview=claim, topics=[claim], questions=[claim]))
    gemini.post.side_effect = None
    thai = client.post("/ask", json=dict(scope="lab", question="ถามอะไรได้บ้าง")).json()
    assert "ส่งคำขอเมื่อไร" in thai["answer"] and "หน้า 1" in thai["answer"]
    gemini.post.side_effect = english_provider
    english = client.post("/ask", json=dict(scope="lab", question="What questions can I ask?")).json()
    assert "page 1" in english["answer"] and "ส่งคำขอ" not in english["answer"]
    assert discovery.cached(doc) is None and discovery.cached(doc, True) is not None
    assert gemini.post.call_count == 2
    assert discovery.english_help("What’s this document about?")
    assert not discovery.matches("What can I ask the IT Desk about guest Wi-Fi?")
    assert not discovery.matches("Help me request guest Wi-Fi")


def test_thai_same_language_and_verbatim_quotes(client):
    quote = "ต้องยื่นคำขอภายในวันพฤหัสบดี เวลา 14:30 น."
    doc = index("thai.pdf", b"thai", [Page(1, quote)])
    question = "ต้องยื่นคำขอภายในวันไหน"

    def provider(body, **kwargs):
        prompt = " ".join(body["systemInstruction"]["parts"][0]["text"].split())
        assert "Answer Thai questions in Thai" in prompt
        item, = json.loads(body["contents"][0]["parts"][0]["text"])["candidates"]
        return envelope(dict(status="answered", answer="วันพฤหัสบดี เวลา 14:30 น.",
                             evidence=[dict(candidate_id=item["candidate_id"], quote=citation)]))

    gemini.post.side_effect = provider
    citation = quote
    result = gemini.ask(question, doc, consent=True, public=True)
    assert result["answer"].startswith("วันพฤหัสบดี") and result["evidence"][0]["quote"] == quote
    citation = "Submit by 14:30 on Thursday."
    assert gemini.ask(question, doc, consent=True, public=True)["diagnostics"]["error"] == "invalid_citation"
