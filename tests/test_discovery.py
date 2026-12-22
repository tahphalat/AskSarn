import json
from unittest.mock import Mock

import pytest

import gemini
import public_gemini

from fastapi.testclient import TestClient

import app
from catalog import index
from ingest import Page


def test_discovery_cache_only_current_primary_document():
    doc = index("sample.pdf", b"sample", [Page(1, "source facts"), Page(2, "other facts")])
    valid = {"question": "What are the facts?", "page": 1, "quote": "source facts"}
    invalid = [
        dict(valid, question="wrong page", page=2),
        dict(valid, question="invented", quote="fabricated"),
        dict(valid, question="wrong type", page=True),
        dict(valid, question=""),
        None,
    ]
    cache = {"sample": {"revision": doc.revision, "items": [*invalid, valid, valid]}}
    result = app.verified_discovery("sample", {"primary": True}, doc, cache)
    assert result == [dict(valid, document_id="sample", revision=doc.revision,
                           url=f"/documents/sample/{doc.revision}#page=1")]
    assert app.verified_discovery("sample", {}, doc, cache) == result
    assert app.verified_discovery("other", {"primary": True}, doc, cache) == []
    cache["sample"]["revision"] = "stale"
    assert app.verified_discovery("sample", {"primary": True}, doc, cache) == []


def test_discovery_catalog_and_missing_cache_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "0")
    path = tmp_path / "cache.json"
    monkeypatch.setattr(app, "DISCOVERY_CACHE", path)
    with TestClient(app.app) as client:
        docs = client.get("/documents").json()
        assert all(not doc["discovery"] and doc["suggestions"] for doc in docs)
        primary = docs[0]
        source = app.app.state.docs[primary["id"]].records[0].page
        item = {"question": "Example question", "page": source.page_number, "quote": source.text[:20]}
        path.write_text(json.dumps({primary["id"]: {
            "revision": app.app.state.docs[primary["id"]].revision, "items": [item]}}), encoding="utf8")
    with TestClient(app.app) as client:
        docs = client.get("/documents").json()
        assert len(docs[0]["discovery"]) == 1
        entry = docs[0]["discovery"][0]
        assert entry["document_id"] == docs[0]["id"]
        assert client.get(entry["url"].split("#")[0]).status_code == 200
        assert all(not doc["discovery"] for doc in docs[1:])


def test_shipped_discovery_cache_serves_all_three_primary_documents(monkeypatch):
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "0")
    with TestClient(app.app) as client:
        docs = client.get("/documents").json()
        primary = [doc for doc in docs if doc.get("primary")]
        assert len(primary) == 3
        for doc in primary:
            assert 3 <= len(doc["discovery"]) <= 5
            for item in doc["discovery"]:
                assert item["document_id"] == doc["id"]
                assert item["url"] == f"{doc['url']}#page={item['page']}"
                assert client.get(doc["url"]).status_code == 200
        assert all(not doc["discovery"] for doc in docs if not doc.get("primary"))


def test_generator_uses_source_pages_and_rejects_fabricated_quote(monkeypatch):
    from scripts import generate_discovery
    import gemini

    doc = index("sample.pdf", b"sample", [Page(1, "source   facts"), Page(2, "other facts")])

    def post(body, **kwargs):
        payload = json.loads(body["contents"][0]["parts"][0]["text"])
        assert payload == [{"page": 1, "text": "source   facts"}, {"page": 2, "text": "other facts"}]
        items = [
            {"question": "Valid?", "page": 1, "quote": "source facts"},
            {"question": "Wrong page?", "page": 2, "quote": "source facts"},
            {"question": "Invented?", "page": 1, "quote": "invented"},
        ]
        return 200, json.dumps({"candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(items)}]}}]}).encode()

    monkeypatch.setattr(gemini, "post", post)
    status, items = generate_discovery.generate("sample", {"primary": True}, doc)
    assert status == 200
    assert items == [{"question": "Valid?", "page": 1, "quote": "source   facts"}]


@pytest.mark.parametrize("enabled", ["0", "1"])
def test_generic_discovery_routes_before_retrieval_and_provider(monkeypatch, enabled):
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", enabled)
    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "0")
    retrieval = Mock(side_effect=AssertionError("Discovery must not retrieve"))
    provider = Mock(side_effect=AssertionError("Discovery must not call Gemini"))
    monkeypatch.setattr(app, "search", retrieval)
    monkeypatch.setattr(gemini, "post", provider)
    with TestClient(app.app) as client:
        for doc in client.get("/documents").json()[:3]:
            for question in ("ทำไรได้บ้าง", "ทำอะไรได้บ้าง", "เอกสารนี้ถามอะไรได้บ้าง",
                             "ถามอะไรได้บ้างคะ?", " จากเอกสารนี้ ถามเรื่องอะไรได้บ้างครับ "):
                payload = {"question": question, "scope": doc["id"]}
                result = client.post("/ask", json=payload)
                assert result.status_code == 200
                answer = result.json()
                assert answer["status"] == "answered" and answer["mode"] == "discovery"
                assert answer["suggestions"] == doc["discovery"]
                assert len(answer["evidence"]) == len(doc["discovery"])
                for item, evidence in zip(doc["discovery"], answer["evidence"]):
                    assert item["question"] in answer["answer"]
                    assert evidence["document_id"] == doc["id"]
                    assert evidence["citation"] == item["url"]
                    assert evidence["excerpt"] == item["quote"]
                    assert client.get(evidence["pdf"]).status_code == 200
                assert client.post("/search", json=payload).json() == answer
        assert client.post("/ask", json={"question": "ทำไรได้บ้าง", "scope": "unknown"}).status_code == 422
        assert app.app.state.public_limiter.total == 0
    retrieval.assert_not_called()
    provider.assert_not_called()


@pytest.mark.parametrize("enabled", ["0", "1"])
def test_content_specific_questions_keep_normal_routing(monkeypatch, enabled):
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", enabled)
    monkeypatch.setattr(public_gemini, "ready", lambda: True)
    provider = Mock(return_value={"mode": "gemini", "status": "answered"})
    retrieval = Mock(return_value={"status": "related", "results": []})
    monkeypatch.setattr(public_gemini, "answer", provider)
    monkeypatch.setattr(app, "search", retrieval)
    questions = {
        "japanese-cookbook": "ข้าวแกงกะหรี่ทำอะไรได้บ้าง",
        "coffee-machine-manual": "เครื่องชงกาแฟทำอะไรได้บ้าง",
        "annual-financial-report": "บริษัทมีรายได้จากอะไรบ้าง",
    }
    with TestClient(app.app) as client:
        for scope, question in questions.items():
            response = client.post("/ask", json={"scope": scope, "question": question})
            assert response.status_code == 200
            if enabled == "1":
                assert response.json()["mode"] == "gemini"
                assert provider.call_args.args[:3] == (question, app.app.state.docs[scope], scope)
            else:
                assert response.json()["status"] == "related"
                assert retrieval.call_args.args == (question, {scope: app.app.state.docs[scope]})
    assert provider.call_count == (3 if enabled == "1" else 0)
    assert retrieval.call_count == (0 if enabled == "1" else 3)


def test_discovery_missing_cache_does_not_fall_through(monkeypatch):
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "1")
    monkeypatch.setattr(app, "load_discovery_cache", lambda: {})
    monkeypatch.setattr(public_gemini, "answer", Mock(side_effect=AssertionError("No Gemini call")))
    with TestClient(app.app) as client:
        response = client.post("/ask", json={"scope": "japanese-cookbook", "question": "ทำไรได้บ้าง"})
        assert response.status_code == 200
        assert response.json() == {"status": "no_evidence", "mode": "discovery",
                                   "answer": "", "suggestions": [], "evidence": []}

def test_generated_discovery_for_unseen_document(monkeypatch):
    import discovery
    from io import BytesIO
    from ingest import read_pdf
    from tests.discovery_fixture import synthetic_pdf

    data = synthetic_pdf()
    doc = index("rooftop-pollinators.pdf", data, read_pdf(BytesIO(data)))
    another = index("another-name.pdf", data, read_pdf(BytesIO(data)))
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "1")
    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "offline-placeholder")
    monkeypatch.setenv("GEMINI_MODEL", gemini.DEFAULT)
    def post(body, **kwargs):
        pages = json.loads(body["contents"][0]["parts"][0]["text"])
        assert len(pages) <= 3
        quote = "Water seedlings every Monday and Thursday."
        claim = dict(text="การรดน้ำต้นกล้า", page=1, quote=quote)
        proposal = dict(overview=claim, topics=[claim],
                        questions=[dict(claim, text="ต้องรดน้ำวันใด")])
        return 200, json.dumps({"candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(proposal)}]}}]}).encode()
    provider = Mock(side_effect=post)
    monkeypatch.setattr(gemini, "post", provider)
    proposal = discovery.get(doc, public=True, consent=True)
    assert proposal is not None
    for question in ("ทำไรได้บ้าง", "ถามอะไรได้บ้าง", "เอกสารนี้เกี่ยวกับอะไร"):
        assert discovery.matches(question)
        result = discovery.response(doc, "new-domain", discovery.get(doc, public=True, consent=True))
        assert result["status"] == "answered"
        assert result["evidence"][0]["excerpt"] in doc.records[0].page.text
    assert not discovery.matches("สวนบนดาดฟ้าทำอะไรได้บ้าง")
    assert provider.call_count == 1
    assert discovery.get(another, public=True, consent=False) is None
    assert discovery.get(another, public=True, consent=True) is not None
    assert provider.call_count == 2


def test_discovery_rejects_invalid_citation_and_does_not_cache(monkeypatch):
    import discovery
    doc = index("sample.pdf", b"sample", [Page(1, "source facts")])
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "1")
    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "offline-placeholder")
    claim = {"text": "คำถาม", "page": 2, "quote": "source facts"}
    proposal = {"overview": claim, "topics": [claim], "questions": [claim]}
    provider = Mock(return_value=(200, json.dumps({"candidates": [{"finishReason": "STOP",
        "content": {"parts": [{"text": json.dumps(proposal)}]}}]}).encode()))
    monkeypatch.setattr(gemini, "post", provider)
    assert discovery.get(doc, public=True, consent=True) is None
    assert doc.discovery is None
    assert discovery.get(doc, public=True, consent=True) is None
    assert provider.call_count == 2


def test_representative_pages_are_bounded():
    import discovery
    doc = index("large.pdf", b"large", [Page(i, "x" * 5000) for i in range(1, 101)])
    pages = discovery.sample_pages(doc)
    assert list(pages) == [1, 50, 100]
    assert sum(map(len, pages.values())) == 12000
