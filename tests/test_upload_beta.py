import json
from time import monotonic
from unittest.mock import Mock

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
    monkeypatch.delenv("ASKSARN_UPLOAD_REQUIRE_INVITE", raising=False)
    monkeypatch.setenv("ASKSARN_UPLOAD_BETA", "1")
    monkeypatch.setenv("ASKSARN_UPLOAD_CODE", "test-code")
    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "0")
    monkeypatch.setattr(gemini, "HTTPSConnection", lambda *a, **k: pytest.fail("Network disabled"))
    with TestClient(app.app) as client:
        yield client


def login(client):
    return client.post("/upload-beta/session", headers=HEADERS, json={"code":"test-code"})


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
    monkeypatch.setenv("ASKSARN_UPLOAD_BETA", "1")
    monkeypatch.setenv("ASKSARN_UPLOAD_HOSTED", "1")
    monkeypatch.delenv("ASKSARN_UPLOAD_ORIGIN", raising=False)
    with TestClient(app.app) as client:
        assert client.get("/upload-beta").status_code == 503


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
    parts = provider.call_args.args[0]["contents"][0]["parts"]
    assert len(parts) == 1 and list(parts[0]) == ["text"]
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


def test_upload_discovery_filters_invalid_pages(client, monkeypatch):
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
        assert len(body["contents"][0]["parts"]) == 1
        claim = dict(text="การรดน้ำต้นกล้า", page=1, quote="Water seedlings every Monday and Thursday.")
        proposal = dict(overview=claim, topics=[claim], questions=[dict(claim, text="รดน้ำวันไหน"),
                        dict(claim, page=99, text="คำถามที่ไม่มีหลักฐาน")])
        return 200, json.dumps({"candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(proposal)}]}}]}).encode()

    monkeypatch.setattr(gemini, "post", post)
    response = client.post("/upload-beta/ask/" + key, headers=HEADERS,
                           json={"question": "ถามอะไรได้บ้าง?", "cloud_consent": True, "pdf_consent": True})
    assert len(calls) == 1
    assert response.status_code == 200
    assert response.json()["status"] == "answered"
    assert response.json()["mode"] == "discovery"
    assert len(response.json()["suggestions"]) == 1
    assert response.json()["evidence"][0]["page"] == 1


def test_upload_discovery_can_answer_when_structured_attempt_fails(client, monkeypatch):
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
    assert len(calls) == 2
    assert response.status_code == 200
    assert response.json()["status"] == "answered"
    assert response.json()["evidence"][0]["page"] == 1


def test_invitation_required(client, monkeypatch):
    path = "/upload-beta/session"
    assert client.get("/config").json()["upload_require_invite"] is True
    for payload in ({}, {"code":"wrong"}, {"code":123}, {"code":"test-code", "x":0}):
        assert client.post(path, headers=HEADERS, json=payload).status_code == 403
    assert client.post(path, headers=HEADERS).status_code == 422
    assert not app.app.state.beta.sessions
    monkeypatch.delenv("ASKSARN_UPLOAD_CODE")
    assert login(client).status_code == 503
    assert not client.cookies
    for _ in range(14):
        assert login(client).status_code == 503
    assert login(client).status_code == 429


ORIGIN = "https://testserver"
BASE = "/upload-beta"
SNAPSHOT = {"name":"อาหาร.pdf", "pages":["ครัวญี่ปุ่น", "", "ราเม็งโชยุ <script>ทดสอบ</script>"]}


@pytest.fixture
def hosted(client, monkeypatch):
    monkeypatch.setenv("ASKSARN_UPLOAD_HOSTED", "1")
    monkeypatch.setenv("ASKSARN_UPLOAD_ORIGIN", ORIGIN)
    monkeypatch.setattr(beta, "parse_worker", lambda *args: pytest.fail("raw parser"))
    monkeypatch.setattr(gemini, "post", lambda *args, **kwargs: pytest.fail("provider"))
    with TestClient(app.app, base_url=ORIGIN, headers={"Origin":ORIGIN, "X-AskSarn":"beta"}) as c:
        result = c.post(BASE+"/session", json={"code":"test-code"})
        assert result.status_code == 200
        cookie = result.headers["set-cookie"].lower()
        assert all(x in cookie for x in ("secure", "httponly", "samesite=strict", "path=/upload-beta"))
        yield c


def test_hosted_validation(hosted, monkeypatch):
    path = BASE+"/document"
    assert hosted.post(path, headers={"Content-Type":"application/pdf"}, content=b"%PDF-").status_code == 415
    assert hosted.post(path, headers={"Origin":"https://elsewhere"}, json=SNAPSHOT).status_code == 403
    for payload in [None, [], {}, dict(SNAPSHOT, revision="fake"), *(
            dict(SNAPSHOT, name=n) for n in ("../file.pdf", "a\\b.pdf", "a.exe", "a\u202e.pdf", ".pdf",
                                               "a"*161+".pdf", 1, "a\ud800.pdf")), *(
            dict(SNAPSHOT, pages=p) for p in ([], [" "], ["\n", ""], [True], [{}], "text",
                                               ["a"]*51, ["ก"*500001], ["a\x00"], ["a\ufffd"],
                                               ["a\udc00"], ["a\u200b"]))]:
        assert hosted.post(path, headers={"Content-Type":"application/json"},
                           content=json.dumps(payload)).status_code == 422
    for raw in [b'{', b'\xff', b'['*2000, b'{"name":"a.pdf","pages":[],"pages":["a"]}']:
        assert hosted.post(path, headers={"Content-Type":"application/json"}, content=raw).status_code == 422
    assert hosted.post(path, headers={"Content-Type":"application/json"},
                       content=iter([b"x"*beta.private.LIMIT, b"x"])).status_code == 413
    store = app.app.state.beta
    assert store.reserved == store.uploads == 0
    assert hosted.get(path).json()["document"] is None
    monkeypatch.setattr(beta, "MAX_BYTES", beta.private.LIMIT-1)
    assert hosted.post(path, json=SNAPSHOT).status_code == 429
    monkeypatch.setattr(beta, "MAX_BYTES", beta.private.LIMIT)
    assert hosted.post(path, json=dict(SNAPSHOT, pages=[""]*49+["ก"*500000])).status_code == 200


def test_hosted_lifecycle(hosted):
    path = BASE+"/document"
    accepted = hosted.post(path, json=SNAPSHOT).json()
    key, revision = accepted["id"], accepted["revision"]
    doc = hosted.get(path).json()["document"]
    assert doc["pages"] == 3 and "download" not in doc
    assert hosted.get(f"{BASE}/files/{key}/{revision}").status_code == 404
    session = next(iter(app.app.state.beta.sessions.values()))
    assert [r.page.page_number for r in session.doc.records] == [1, 3]
    assert json.loads(session.doc.data) == SNAPSHOT
    ask = BASE+"/ask/"+key
    payload = dict(question="ราเม็ง", cloud_consent=True)
    assert hosted.post(ask, json=payload).status_code == 404
    assert hosted.post(ask, json=dict(payload, revision=revision, pdf_consent=True)).status_code == 422
    assert hosted.post(ask, json=dict(payload, revision="old")).status_code == 404
    assert hosted.post(ask, json=dict(payload, revision=revision, cloud_consent=False)).status_code == 422
    other = TestClient(app.app, base_url=ORIGIN, headers={"Origin":ORIGIN,"X-AskSarn":"beta"})
    assert other.post(BASE+"/session", json={"code":"test-code"}).status_code == 200
    assert other.post(ask, json=dict(payload, revision=revision)).status_code == 404
    assert other.delete(path+"/"+key).status_code == 404
    other.close()
    assert hosted.delete(path+"/"+key).status_code == 200
    assert session.doc is None
    changed = hosted.post(path, json=dict(SNAPSHOT, pages=["ราเม็ง"])).json()
    assert changed["revision"] != revision and changed["id"] != key
    session.last -= beta.TTL + 1
    assert hosted.get(path).status_code == 401


def test_consent_is_bound_to_current_document_and_session(hosted, monkeypatch):
    from scripts.check_browser_upload import provider

    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "1")
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "offline-placeholder")
    monkeypatch.setenv("GEMINI_MODEL", gemini.DEFAULT)
    mocked = Mock(side_effect=provider)
    monkeypatch.setattr(gemini, "post", mocked)
    path = BASE + "/document"
    accepted = hosted.post(path, json=SNAPSHOT).json()
    ask = BASE + "/ask/" + accepted["id"]
    discovery = dict(question="ถามอะไรได้บ้าง?", revision=accepted["revision"])
    question = dict(discovery, question="ราเม็งโชยุ")

    for payload in (discovery, question, dict(discovery, cloud_consent=1)):
        assert hosted.post(ask, json=payload).status_code == 422
    assert hosted.post(ask, json=dict(discovery, cloud_consent=True, revision="stale")).status_code == 404
    assert not hosted.get(path).json()["document"]["cloud_consent"]
    mocked.assert_not_called()

    assert hosted.post(ask, json=dict(discovery, cloud_consent=True)).json()["mode"] == "discovery"
    assert hosted.get(path).json()["document"]["cloud_consent"]
    assert hosted.post(ask, json=discovery).json()["mode"] == "discovery"
    assert hosted.post(ask, json=question).json()["status"] == "answered"
    assert mocked.call_count == 2

    assert hosted.delete(path + "/" + accepted["id"]).status_code == 200
    replacement = hosted.post(path, json=SNAPSHOT).json()
    assert replacement["id"] != accepted["id"] and replacement["revision"] == accepted["revision"]
    assert hosted.post(ask, json=question).status_code == 404
    assert hosted.post(BASE + "/ask/" + replacement["id"], json=discovery).status_code == 422

    session = app.app.state.beta.sessions[hosted.cookies.get("asksarn_beta")]
    session.last -= beta.TTL + 1
    assert hosted.post(BASE + "/ask/" + replacement["id"], json=dict(discovery, cloud_consent=True)).status_code == 401
    assert hosted.post(BASE + "/session", json={"code":"test-code"}).status_code == 200
    next_doc = hosted.post(path, json=SNAPSHOT).json()
    assert hosted.post(BASE + "/ask/" + next_doc["id"], json=question).status_code == 422
    assert mocked.call_count == 2


@pytest.fixture
def anonymous(client, monkeypatch):
    monkeypatch.setenv("ASKSARN_UPLOAD_HOSTED", "1")
    monkeypatch.setenv("ASKSARN_UPLOAD_ORIGIN", ORIGIN)
    monkeypatch.setenv("ASKSARN_UPLOAD_REQUIRE_INVITE", "0")
    monkeypatch.delenv("ASKSARN_UPLOAD_CODE")
    monkeypatch.setattr(beta, "parse_worker", lambda *_: pytest.fail("raw parser"))
    with TestClient(app.app, base_url=ORIGIN, headers={"Origin": ORIGIN, "X-AskSarn":"beta"}) as c:
        yield c


def test_anonymous_session_boundary(anonymous, monkeypatch):
    session_path = BASE + "/session"
    assert anonymous.get("/config").json()["upload_require_invite"] is False
    assert anonymous.get(BASE + "/document").status_code == 401
    assert anonymous.post(session_path, headers={"Origin":"https://elsewhere"}, json={}).status_code == 403
    assert anonymous.post(session_path, headers={"X-AskSarn":""}, json={}).status_code == 403
    assert anonymous.post("http://testserver" + session_path, json={}).status_code == 403
    assert anonymous.post(session_path, content=b"{}").status_code == 415
    assert anonymous.post(session_path, headers={"Content-Encoding":"gzip"}, json={}).status_code == 415
    assert anonymous.post(session_path, json={"code":"anything"}).status_code == 422
    assert anonymous.post(session_path, json={"x":"a"*1024}).status_code == 413
    assert not app.app.state.beta.sessions
    response = anonymous.post(session_path, json={})
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert all(flag in cookie for flag in ("secure", "httponly", "samesite=strict", "path=/upload-beta"))
    token = anonymous.cookies.get("asksarn_beta")
    assert anonymous.post(session_path, json={}).status_code == 200
    assert anonymous.cookies.get("asksarn_beta") == token
    assert len(app.app.state.beta.sessions) == 1

    monkeypatch.setenv("ASKSARN_UPLOAD_REQUIRE_INVITE", "no")
    assert anonymous.post(session_path, json={}).status_code == 503
    assert anonymous.get(BASE + "/document").status_code == 503
    assert "upload_beta" not in anonymous.get("/config").json()
    monkeypatch.setenv("ASKSARN_UPLOAD_REQUIRE_INVITE", "1")
    assert anonymous.get(BASE + "/document").status_code == 401
    assert anonymous.post(session_path, json={}).status_code == 503
    monkeypatch.setenv("ASKSARN_UPLOAD_REQUIRE_INVITE", "0")
    monkeypatch.delenv("ASKSARN_UPLOAD_HOSTED")
    assert anonymous.post(session_path, json={}).status_code == 503


def test_anonymous_session_creation_caps(anonymous, monkeypatch):
    session_path = BASE + "/session"
    for _ in range(beta.MAX_ANONYMOUS_SESSIONS_PER_ADDRESS):
        assert anonymous.post(session_path, json={}).status_code == 200
        anonymous.cookies.clear()
    for i in range(beta.MAX_ANONYMOUS_SESSIONS_PER_ADDRESS, 20):
        assert anonymous.post(session_path, headers={"X-Forwarded-For":f"192.0.2.{i}"}, json={}).status_code == 429
    store = app.app.state.beta
    assert len(store.sessions) == beta.MAX_ANONYMOUS_SESSIONS_PER_ADDRESS
    for session in store.sessions.values():
        session.last -= beta.TTL + 1
    assert anonymous.post(session_path, json={}).status_code == 429
    store.login_hits = [t - 61 for t in store.login_hits]

    monkeypatch.setattr(beta, "MAX_SESSIONS", 1)
    assert anonymous.post(session_path, json={}).status_code == 200
    other = TestClient(app.app, base_url=ORIGIN, client=("192.0.2.1", 1234), headers=anonymous.headers)
    try:
        assert other.post(session_path, json={}).status_code == 429
    finally:
        other.close()


def test_anonymous_questions_share_limits_across_cookies(anonymous, monkeypatch):
    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "1")
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "offline-placeholder")
    monkeypatch.setenv("GEMINI_MODEL", gemini.DEFAULT)
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI_RPM", "1")
    monkeypatch.setattr(beta, "MAX_SESSION_CALLS", 2)
    transport = Mock(return_value=(503, b"{}"))
    monkeypatch.setattr(gemini, "post", transport)
    path = BASE + "/document"

    def create_session_document():
        assert anonymous.post(BASE + "/session", json={}).status_code == 200
        assert anonymous.post(path, content=b"%PDF-", headers={"Content-Type":"application/pdf"}).status_code == 415
        response = anonymous.post(path, json=SNAPSHOT)
        assert response.status_code == 200
        return response.json()

    first = create_session_document()
    question = dict(question="ราเม็งโชยุ", revision=first["revision"], cloud_consent=True)
    assert anonymous.post(BASE + "/ask/" + first["id"], json=question).status_code == 503
    anonymous.cookies.clear()
    second = create_session_document()
    assert anonymous.delete(path + "/" + first["id"]).status_code == 404
    assert anonymous.post(BASE + "/ask/" + first["id"], json=question).status_code == 404
    result = anonymous.post(BASE + "/ask/" + second["id"], json=question)
    assert result.status_code == 429 and "Retry-After" in result.headers
    anonymous.cookies.clear()
    third = create_session_document()
    result = anonymous.post(BASE + "/ask/" + third["id"], json=question)
    assert result.status_code == 429 and "Retry-After" not in result.headers
    assert transport.call_count == app.app.state.public_limiter.total == 1


def test_hosted_assets(hosted):
    path = BASE+"/pdf-local/"
    assert hosted.get("/").headers["x-frame-options"] == "DENY"
    assert hosted.get(path+"README.md").status_code == 404
    csp = hosted.get(path+"frame.html").headers["content-security-policy"]
    assert "connect-src 'none'" in csp and "worker-src blob:" in csp
    assert "sandbox allow-scripts" in csp and "allow-same-origin" not in csp
    assert hosted.get(path+"frame.mjs").headers["access-control-allow-origin"] == "*"


def test_reservation_released_on_expiry(hosted, monkeypatch):
    store = app.app.state.beta
    original = beta.text_document

    def expire(data):
        assert store.reserved == beta.private.LIMIT and store.uploads == 1
        next(iter(store.sessions.values())).last -= beta.TTL + 1
        return original(data)

    monkeypatch.setattr(beta, "text_document", expire)
    assert hosted.post(BASE+"/document", json=SNAPSHOT).status_code == 401
    assert not store.sessions and store.reserved == store.uploads == 0


def test_hosted_json_structure_checked_before_allocation(monkeypatch):
    # Quoted JSON punctuation and escapes are ordinary page data.
    pages = ['ก"[,{}\\' * 100] * 50
    doc = beta.text_document(json.dumps(dict(SNAPSHOT, pages=pages)).encode())
    assert [r.page.text for r in doc.records] == pages
    monkeypatch.setattr(beta, "strict_json", lambda _: pytest.fail("unexpected JSON allocation"))
    for value in (b'[]', b'{}', b'0', b'""'):
        raw = b'{"name":"a.pdf","pages":[' + (value+b',')*10000 + b'0]}'
        with pytest.raises(beta.HTTPException) as exc:
            beta.text_document(raw)
        assert exc.value.status_code == 422


def test_hosted_snapshot_capacity_includes_decoded_text(hosted, monkeypatch):
    path = BASE + "/document"
    wide = dict(SNAPSHOT, pages=["ก"*499_999 + "😀"])
    accepted = hosted.post(path, json=wide).json()
    store = app.app.state.beta
    snapshot = store.snapshots[accepted["id"]]
    assert beta.snapshot_bytes(snapshot) >= len(snapshot.data) + 2_000_000
    monkeypatch.setattr(beta, "MAX_BYTES", beta.private.LIMIT + len(snapshot.data) + 1)
    with_session = TestClient(app.app, base_url=ORIGIN, headers={"Origin": ORIGIN, "X-AskSarn": "beta"})
    try:
        assert with_session.post(BASE+"/session", json={"code": "test-code"}).status_code == 200
        assert with_session.post(path, json=SNAPSHOT).status_code == 429
        assert hosted.delete(path+"/"+accepted["id"]).status_code == 200
        # A concurrent reader still owns this snapshot until it returns.
        assert with_session.post(path, json=SNAPSHOT).status_code == 429
        del snapshot
        assert with_session.post(path, json=SNAPSHOT).status_code == 200
    finally:
        with_session.close()


@pytest.mark.parametrize("discovery", [True, False])
def test_delete_during_question_blocks_later_transmission(hosted, monkeypatch, discovery):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "1")
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "offline-placeholder")
    monkeypatch.setenv("GEMINI_MODEL", gemini.DEFAULT)
    accepted = hosted.post(BASE+"/document", json=SNAPSHOT).json()
    key = accepted["id"]
    started, resume = Event(), Event()
    calls = []
    rank = gemini.public_candidates

    def pause():
        started.set()
        assert resume.wait(5)

    def provider(body, **kwargs):
        calls.append(body)
        pause()
        return 503, b'{}'

    def candidates(*args):
        pause()
        return rank(*args)

    monkeypatch.setattr(gemini, "post", provider)
    monkeypatch.setattr(gemini, "public_candidates", candidates)
    payload = dict(question="ถามอะไรได้บ้าง?" if discovery else "ราเม็งโชยุ",
                   revision=accepted["revision"], cloud_consent=True)
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(hosted.post, BASE+"/ask/"+key, json=payload)
        try:
            assert started.wait(5)
            assert hosted.delete(BASE+"/document/"+key).status_code == 200
        finally:
            resume.set()
        assert result.result().status_code == 404
    assert len(calls) == (1 if discovery else 0)
    assert app.app.state.beta.requests == app.app.state.public_limiter.active == 0


def test_ocr_disabled_and_isolated_assets(hosted, monkeypatch):
    import base64
    import hashlib
    import ocr_assets
    base = BASE + "/ocr-local/"
    monkeypatch.delenv("ASKSARN_BROWSER_OCR", raising=False)
    assert "browser_ocr" not in hosted.get("/config").json()
    assert hosted.get(base+"frame.html").status_code == 404
    assert hosted.post(BASE+"/document", json=dict(SNAPSHOT, sources="NBO")).status_code == 422
    monkeypatch.setenv("ASKSARN_BROWSER_OCR", "1")
    assert hosted.get("/config").json()["browser_ocr"] is True
    pdf = hosted.get(BASE+"/pdf-local/frame.html")
    assert "wasm-unsafe-eval" not in pdf.headers["content-security-policy"]
    assert "Apache License" in hosted.get(base+"licenses.txt").text
    frame = hosted.get(base+"frame.html")
    csp = frame.headers["content-security-policy"]
    script = frame.content.split(b"<script>")[1].split(b"</script>")[0]
    digest = base64.b64encode(hashlib.sha256(script).digest()).decode()
    assert f"script-src 'sha256-{digest}' 'wasm-unsafe-eval';" in csp
    assert "sandbox allow-scripts" in csp and "allow-same-origin" not in csp
    assert "connect-src 'none'" in csp and "worker-src blob:" in csp
    assert "access-control-allow-origin" not in frame.headers
    for name, pin in ocr_assets.PINS.items():
        data = ocr_assets.verified(name)
        assert hashlib.sha256(data).hexdigest() == pin
        if name.endswith(".js"):
            assert hosted.get(base+name).status_code == 404
        else:
            assert hosted.get(base+name).content == data
    for name in ("worker.js", "boot.js", "LICENSE", "vendor"):
        assert hosted.get(base+name).status_code == 404


def test_ocr_schema_and_revision(hosted, monkeypatch):
    monkeypatch.setenv("ASKSARN_BROWSER_OCR", "1")
    path = BASE + "/document"
    for sources in (None, ["N", "B", "O"], "N", "NBX", "NOO", "NBS", "NNN", "NBOO"):
        assert hosted.post(path, json=dict(SNAPSHOT, sources=sources)).status_code == 422
    for payload in (dict(SNAPSHOT, pages=["ก"]*6, sources="O"*6),
                    dict(SNAPSHOT, pages=["ก"]+[""]*5, sources="OFFFFF"),
                    dict(SNAPSHOT, pages=[" "], sources="O"),
                    dict(SNAPSHOT, pages=["ก"*100001], sources="O"),
                    dict(SNAPSHOT, sources="NBO", image="no")):
        assert hosted.post(path, json=payload).status_code == 422
    assert hosted.post(path, content=b"x"*(beta.private.LIMIT+1),
                       headers={"Content-Type":"application/json"}).status_code == 413
    raw = beta.text_document(json.dumps(SNAPSHOT).encode())
    doc = hosted.post(path, json=dict(SNAPSHOT, sources="NBO")).json()
    assert raw.revision != doc["revision"]
    assert hosted.get(path).json()["document"]["sources"] == "NBO"
    assert hosted.post(BASE+"/ask/"+doc["id"], json=dict(question="ทำอะไร", revision=raw.revision,
                                                          cloud_consent=True)).status_code == 404
    assert hosted.delete(path+"/"+doc["id"]).status_code == 200
    assert hosted.post(path, json=dict(SNAPSHOT, pages=[""]*49+["ก"], sources="B"*48+"FO")).status_code == 200
    assert hosted.get(path).json()["document"]["cloud_consent"] is False
