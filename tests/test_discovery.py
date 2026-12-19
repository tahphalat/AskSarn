import json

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
    assert app.verified_discovery("sample", {}, doc, cache) == []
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
