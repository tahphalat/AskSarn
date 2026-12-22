import json
from time import monotonic

import pytest
from fastapi.testclient import TestClient

import app
import gemini
import upload_beta as beta

HEADERS = {"Origin": "http://testserver", "X-AskSarn": "beta"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv("ASKSARN_UPLOAD_HOSTED", raising=False)
    monkeypatch.delenv("ASKSARN_UPLOAD_ORIGIN", raising=False)
    monkeypatch.setenv("ASKSARN_UPLOAD_BETA", "1")
    monkeypatch.delenv("ASKSARN_UPLOAD_CODE", raising=False)
    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "0")
    monkeypatch.setattr(gemini, "HTTPSConnection", lambda *a, **k: pytest.fail("Network disabled"))
    with TestClient(app.app) as client:
        yield client


def login(client):
    return client.post("/upload-beta/session", headers=HEADERS)


def upload(client, data=None):
    return client.post("/upload-beta/document", headers={**HEADERS, "Content-Type": "application/pdf"},
                       content=app.DEMO_PDF.read_bytes() if data is None else data)


def test_upload_lifecycle_and_isolation(client):
    assert client.get("/upload-beta").status_code == 200
    assert client.post("/upload-beta/session", json={"code": "test-code"}).status_code == 403
    assert login(client).status_code == 200
    result = upload(client)
    assert result.status_code == 200
    key, revision = result.json()["id"], result.json()["revision"]
    url = f"/upload-beta/files/{key}/{revision}"
    response = client.get(url)
    assert response.content == app.DEMO_PDF.read_bytes()
    assert response.headers["content-disposition"].startswith("attachment")
    assert upload(client).status_code == 409
    assert client.post(f"/upload-beta/ask/{key}", headers=HEADERS, json={"question": "test"}).status_code == 422
    other = TestClient(app.app)
    assert login(other).status_code == 200
    assert other.get("/upload-beta/document").json()["document"] is None
    assert other.get(url).status_code == 404
    assert other.delete(f"/upload-beta/document/{key}", headers=HEADERS).status_code == 404
    assert other.post(f"/upload-beta/ask/{key}", headers=HEADERS, json={"question": "test", "cloud_consent": True}).status_code == 404
    other.close()
    assert client.get(url.replace(revision, "stale")).status_code == 404
    assert client.delete(f"/upload-beta/document/{key}", headers=HEADERS).status_code == 200
    assert client.get(url).status_code == 404
    assert upload(client).status_code == 200
    for session in app.app.state.beta.sessions.values():
        session.last = monotonic() - beta.TTL - 1
    assert client.get("/upload-beta/document").status_code == 401


def test_invalid_upload_and_limits(client):
    assert login(client).status_code == 200
    assert client.post("/upload-beta/document", headers=HEADERS, content=b"text").status_code == 415
    assert upload(client, b"not a pdf").status_code == 422
    assert upload(client, b"x" * (beta.private.LIMIT + 1)).status_code == 413
    assert client.get("/upload-beta/document").json()["document"] is None


def test_beta_disabled_and_hosted_fail_closed(monkeypatch):
    monkeypatch.delenv("ASKSARN_UPLOAD_BETA", raising=False)
    with TestClient(app.app) as client:
        assert client.get("/upload-beta").status_code == 404
        assert client.get("/documents").status_code == 200
    monkeypatch.setenv("ASKSARN_UPLOAD_HOSTED", "1")
    monkeypatch.delenv("ASKSARN_UPLOAD_SANDBOX_READY", raising=False)
    assert not beta.isolated()
    monkeypatch.setenv("ASKSARN_UPLOAD_SANDBOX_READY", "1")
    monkeypatch.setattr(beta.shutil, "which", lambda _: None)
    assert not beta.isolated()


def test_cloud_consent_and_scoped_citations(client, monkeypatch):
    assert login(client).status_code == 200
    result = upload(client).json()
    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "1")
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "offline-placeholder")
    monkeypatch.setenv("GEMINI_MODEL", gemini.DEFAULT)
    def post(body, **kwargs):
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        candidate = data["candidates"][0]
        proposal = dict(status="answered", answer="คำตอบ", evidence=[
            dict(candidate_id=candidate["candidate_id"], quote=candidate["text"][:25])])
        return 200, json.dumps({"candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(proposal)}]}}]}).encode()
    monkeypatch.setattr(gemini, "post", post)
    path = "/upload-beta/ask/" + result["id"]
    assert client.post(path, headers=HEADERS, json={"question": "test", "cloud_consent": False}).status_code == 422
    answer = client.post(path, headers=HEADERS, json={"question": "การเบิกค่าเดินทาง", "cloud_consent": True})
    assert answer.status_code == 200
    assert answer.json()["status"] == "answered"
    evidence = answer.json()["evidence"][0]
    assert result["revision"] in evidence["download"]
    assert client.get(evidence["download"]).status_code == 200


@pytest.mark.parametrize("encrypted", [False, True])
def test_blank_and_encrypted_pdf_rejected(client, encrypted):
    from io import BytesIO
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    if encrypted:
        writer.encrypt("test-password")
    stream = BytesIO()
    writer.write(stream)
    assert login(client).status_code == 200
    assert upload(client, stream.getvalue()).status_code == 422
    assert client.get("/upload-beta/document").json()["document"] is None


def test_session_and_storage_caps(client, monkeypatch):
    monkeypatch.setattr(beta, "MAX_SESSIONS", 1)
    assert login(client).status_code == 200
    assert login(client).status_code == 429
    monkeypatch.setattr(beta, "MAX_BYTES", beta.private.LIMIT - 1)
    assert upload(client).status_code == 429


def test_upload_discovery_cache_is_session_local_and_consent_gated(client, monkeypatch):
    from tests.discovery_fixture import synthetic_pdf
    from unittest.mock import Mock

    assert login(client).status_code == 200
    data = synthetic_pdf()
    key = upload(client, data).json()["id"]
    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "1")
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "offline-placeholder")
    claim = dict(text="การรดน้ำต้นกล้า", page=1, quote="Water seedlings every Monday and Thursday.")
    proposal = dict(overview=claim, topics=[claim], questions=[dict(claim, text="รดน้ำวันไหน")])
    provider = Mock(return_value=(200, json.dumps({"candidates": [{"finishReason": "STOP",
        "content": {"parts": [{"text": json.dumps(proposal)}]}}]}).encode()))
    monkeypatch.setattr(gemini, "post", provider)
    path = "/upload-beta/ask/" + key
    payload = {"question": "เอกสารนี้เกี่ยวกับอะไร", "cloud_consent": True, "pdf_consent": True}
    first = client.post(path, headers=HEADERS, json=payload)
    assert first.json()["status"] == "answered"
    assert client.post(path, headers=HEADERS, json=payload).json() == first.json()
    assert provider.call_count == 1
    import base64
    parts = provider.call_args.args[0]["contents"][0]["parts"]
    assert parts[1]["inlineData"]["mimeType"] == "application/pdf"
    assert base64.b64decode(parts[1]["inlineData"]["data"]) == data
    assert client.post(path, headers=HEADERS, json=dict(payload, cloud_consent=False)).status_code == 422
    other = TestClient(app.app)
    assert login(other).status_code == 200
    assert other.post(path, headers=HEADERS, json=payload).status_code == 404
    second_key = upload(other, data).json()["id"]
    second = other.post("/upload-beta/ask/" + second_key, headers=HEADERS, json=payload)
    assert second.json()["status"] == "answered"
    assert provider.call_count == 2
    assert key in first.json()["evidence"][0]["download"]
    assert second_key in second.json()["evidence"][0]["download"]
    other.close()


def test_integrated_metadata_filename_and_revision(client):
    assert client.get("/config").json()["upload_beta"] is True
    assert login(client).status_code == 200
    headers = {**HEADERS, "Content-Type": "application/pdf", "X-Filename": "garden%20notes.pdf"}
    assert client.post("/upload-beta/document", headers={**headers, "X-Filename": "..%2Fbad.pdf"},
                       content=app.DEMO_PDF.read_bytes()).status_code == 415
    result = client.post("/upload-beta/document", headers=headers, content=app.DEMO_PDF.read_bytes())
    assert result.status_code == 200
    doc = client.get("/upload-beta/document").json()["document"]
    assert doc["name"] == "garden notes.pdf"
    assert doc["pages"] == 2
    assert doc["suggestions"] == []
    assert all(item["id"] != doc["id"] for item in client.get("/documents").json())
    assert client.get(doc["download"]).content == app.DEMO_PDF.read_bytes()
    assert client.post("/upload-beta/ask/" + doc["id"], headers=HEADERS,
                       json={"question": "test", "revision": "stale", "cloud_consent": True}).status_code == 404


def test_uploaded_cross_language_grounding(client, monkeypatch):
    from tests.discovery_fixture import synthetic_pdf
    assert login(client).status_code == 200
    result = upload(client, synthetic_pdf()).json()
    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "1")
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "offline-placeholder")
    def post(body, **kwargs):
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        candidate = data["candidates"][0]
        quote = "Water seedlings every Monday and Thursday."
        assert quote in candidate["text"]
        proposal = dict(status="answered", answer="วันจันทร์และพฤหัสบดี", evidence=[
            dict(candidate_id=candidate["candidate_id"], quote=quote)])
        return 200, json.dumps({"candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(proposal)}]}}]}).encode()
    monkeypatch.setattr(gemini, "post", post)
    answer = client.post("/upload-beta/ask/" + result["id"], headers=HEADERS,
                         json={"question": "รดน้ำต้นกล้าวันไหน", "cloud_consent": True})
    assert answer.json()["status"] == "answered"
    assert answer.json()["evidence"][0]["page"] == 1


def test_upload_discovery_falls_back_to_grounded_gemini(client, monkeypatch):
    from tests.discovery_fixture import synthetic_pdf

    assert login(client).status_code == 200
    key = upload(client, synthetic_pdf()).json()["id"]
    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "1")
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "offline-placeholder")
    calls = []

    def post(body, **kwargs):
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        calls.append(data)
        if len(calls) == 1:
            assert "inlineData" in body["contents"][0]["parts"][1]
            return 503, b'{}'
        assert len(body["contents"][0]["parts"]) == 1
        claim = dict(text="การรดน้ำต้นกล้า", page=1, quote="Water seedlings every Monday and Thursday.")
        proposal = dict(overview=claim, topics=[claim], questions=[dict(claim, text="รดน้ำวันไหน"),
                        dict(claim, page=99, text="คำถามที่ไม่มีหลักฐาน")])
        return 200, json.dumps({"candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(proposal)}]}}]}).encode()

    monkeypatch.setattr(gemini, "post", post)
    response = client.post("/upload-beta/ask/" + key, headers=HEADERS,
                           json={"question": "ถามอะไรได้บ้าง?", "cloud_consent": True, "pdf_consent": True})
    assert len(calls) == 2
    assert response.status_code == 200
    assert response.json()["status"] == "answered"
    assert response.json()["mode"] == "discovery"
    assert len(response.json()["suggestions"]) == 1
    assert response.json()["evidence"][0]["page"] == 1


def test_upload_discovery_can_answer_when_both_structured_attempts_fail(client, monkeypatch):
    from tests.discovery_fixture import synthetic_pdf

    assert login(client).status_code == 200
    key = upload(client, synthetic_pdf()).json()["id"]
    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "1")
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "offline-placeholder")
    calls = []

    def post(body, **kwargs):
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        calls.append(data)
        if len(calls) <= 2:
            return 200, b'{}'
        assert "ตัวอย่างคำถาม" in data["question"]
        candidate = data["candidates"][0]
        proposal = dict(status="answered", answer="รดน้ำต้นกล้าวันไหนได้บ้าง?", evidence=[
            dict(candidate_id=candidate["candidate_id"], quote="Water seedlings every Monday and Thursday.")])
        return 200, json.dumps({"candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(proposal)}]}}]}).encode()

    monkeypatch.setattr(gemini, "post", post)
    response = client.post("/upload-beta/ask/" + key, headers=HEADERS,
                           json={"question": "ถามอะไรได้บ้าง?", "cloud_consent": True, "pdf_consent": True})
    assert len(calls) == 3
    assert response.status_code == 200
    assert response.json()["status"] == "answered"
    assert response.json()["evidence"][0]["page"] == 1
