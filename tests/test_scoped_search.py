from hashlib import sha256
from io import BytesIO
import json

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter

import app
import catalog
from ingest import Page


@pytest.fixture
def client():
    with TestClient(app.app) as session:
        yield session


def find(client, scope, question="การเบิกค่าเดินทาง"):
    response = client.post("/search", json={"question": question, "scope": scope})
    assert response.status_code == 200
    return response.json()


def test_deadlines_keep_original_sources(client):
    both = find(client, "all")
    assert both["status"] == "related"
    assert {r["document_id"] for r in both["results"]} == {"travel", "training"}
    for key, days, path in [
        ("travel", "30 วัน", app.DEMO_PDF),
        ("training", "15 วัน", app.TRAINING_PDF),
    ]:
        hits = find(client, key)["results"]
        assert len(hits) == 1
        hit = hits[0]
        assert hit in both["results"] and hit["document_id"] == key
        assert hit["filename"] == path.name and hit["page"] == 2
        assert hit["url"] == hit["pdf"] + "#page=2"
        data = client.get(hit["pdf"]).content
        assert data == path.read_bytes()
        assert sha256(data).hexdigest() == hit["revision"]
        assert days in hit["excerpt"]
        assert hit["excerpt"] in PdfReader(BytesIO(data)).pages[1].extract_text()
        assert client.get(f"/documents/{key}/stale").status_code == 404
    assert client.get(app.PDF_URL).content == app.DEMO_PDF.read_bytes()


def test_document_metadata_lists_current_pdf_routes(client):
    response = client.get("/documents")
    assert response.headers["Cache-Control"] == "no-store"
    documents = response.json()
    assert [doc["id"] for doc in documents] == ["japanese-cookbook", "coffee-machine-manual", "annual-financial-report", "travel", "training"]
    for doc in documents:
        assert doc["filename"] == app.document_registry()[doc["id"]]["path"].name
        assert doc["name"] and doc["description"] and doc["suggestions"]
        assert doc["page_count"] == doc["pages"] == len(PdfReader(app.document_registry()[doc["id"]]["path"]).pages)
        assert doc["url"].startswith(f"/documents/{doc['id']}/")
        assert client.get(doc["url"]).status_code == 200


def test_scope_must_be_explicit_and_unique(client):
    for fields in [{}, {"scope": ""}, {"scope": "training.pdf"}, {"scope": "unknown"},
                   {"scope": ["travel", "training"]}, {"scope": "all", "document_id": "travel"}]:
        response = client.post("/search", json={"question": "การเบิกค่าเดินทาง", **fields})
        assert response.status_code == 422
    assert client.post("/ask", json={"question": "การเบิกค่าเดินทาง", "scope": "training"}).status_code == 422


def test_search_never_promotes_a_match_to_an_answer(client):
    pets = "พาสัตว์เลี้ยงไปด้วยได้ไหม"
    assert client.post("/ask", json={"question": pets}).json()["status"] == "no_evidence"
    assert find(client, "travel", "การเดินทางเพื่อปฏิบัติงาน พาสัตว์เลี้ยงไปด้วยได้ไหม")["status"] == "related"
    assert find(client, "all", "ดาราศาสตร์") == dict(status="no_match", results=[], warnings=[])


def test_duplicate_names_gap_limit_and_version(tmp_path, monkeypatch):
    first = tmp_path / "same.pdf"
    second = tmp_path / "other" / first.name
    second.parent.mkdir()
    second.write_bytes(app.TRAINING_PDF.read_bytes())
    writer = PdfWriter()
    writer.add_blank_page(width=500, height=500)
    for _ in range(4):
        writer.add_page(PdfReader(app.DEMO_PDF).pages[1])
    writer.write(first)
    monkeypatch.setattr(app, "DEMO_PDF", first)
    monkeypatch.setattr(app, "TRAINING_PDF", second)
    with TestClient(app.app) as client:
        original = next(doc for doc in client.get("/documents").json() if doc["id"] == "travel")
        assert original["page_count"] == 5
        first.write_bytes(second.read_bytes())
        travel = find(client, "travel")
        assert "หน้า 1" in travel["warnings"][0]
        assert [r["page"] for r in travel["results"]] == [2, 3, 4]
        training = find(client, "training")
        assert not training["warnings"]
        assert len(find(client, "all")["results"]) == 3
        a, b = travel["results"][0], training["results"][0]
        assert a["filename"] == b["filename"]
        assert a["revision"] != b["revision"]
        assert client.get(a["pdf"]).content != client.get(b["pdf"]).content
        assert client.get(b["pdf"].replace("/training/", "/travel/")).status_code == 404
        assert next(doc for doc in client.get("/documents").json() if doc["id"] == "travel") == original
    with TestClient(app.app) as client:
        updated = next(doc for doc in client.get("/documents").json() if doc["id"] == "travel")
        assert updated["page_count"] == len(PdfReader(first).pages)
        assert updated["url"] != original["url"]


def test_unreadable_pages_are_flagged(monkeypatch):
    pages = [Page(1, "bad\x01"), Page(2, "\ufffd"), Page(3, "อ่านได้")]
    monkeypatch.setattr(catalog, "read_pdf", lambda _: pages)
    doc = catalog.load(app.DEMO_PDF)
    assert len(doc.warnings) == 2
    assert doc.page_count == 3
    assert doc.records[0].page.page_number == 3
    pages.pop()
    with pytest.raises(ValueError, match="No readable"):
        catalog.load(app.DEMO_PDF)

@pytest.mark.parametrize("case", json.loads(
    (app.ROOT / "evaluation/multidomain_mini_v1/eval_cases.json").read_text(encoding="utf8")
), ids=lambda case: case["id"])
def test_multidomain_offline_scope_and_revision(client, monkeypatch, case):
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "0")
    scope = case["document_id"]
    question = case["question"]
    expected = find(client, scope, question)
    assert client.post("/ask", json={"scope": scope, "question": question}).json() == expected
    suggested = find(client, scope, app.document_registry()[scope]["suggestions"][0])
    assert suggested["results"]
    for hit in expected["results"] + suggested["results"]:
        assert hit["document_id"] == scope
        assert hit["url"] == f"{hit['pdf']}#page={hit['page']}"
        data = client.get(hit["pdf"]).content
        assert sha256(data).hexdigest() == hit["revision"]
        assert data == app.document_registry()[scope]["path"].read_bytes()
        assert hit["excerpt"] in PdfReader(BytesIO(data)).pages[hit["page"] - 1].extract_text()
        assert client.get(f"/documents/{scope}/stale").status_code == 404
        for other in app.document_registry():
            if other != scope:
                assert client.get(f"/documents/{other}/{hit['revision']}").status_code == 404


def test_ask_rejects_invalid_scopes(client):
    for scope in ("all", "unknown", "", "japanese-cookbook.pdf", ["travel"]):
        assert client.post("/ask", json={"question": "test", "scope": scope}).status_code == 422
