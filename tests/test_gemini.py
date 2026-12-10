import json
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import app
import gemini
from catalog import load
from evaluation import gemini_run
from evaluation.run import read

Q = "ต้องขออนุมัติเมื่อไร และกลับมาเบิกได้ภายในกี่วัน การอนุมัติการเดินทาง การเบิกค่าเดินทาง"
DOC = load(app.DEMO_PDF)


def envelope(value):
    candidate = {"finishReason":"STOP","content":{"parts":[{"text":json.dumps(value)}]}}
    return 200,json.dumps({"candidates":[candidate],"usageMetadata":{"totalTokenCount":99}}).encode()


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.delenv("RENDER",raising=False)
    for k,v in dict(ASKSARN_PRIVATE="1",ASKSARN_ANSWER_STRATEGY="gemini",
                    ASKSARN_ALLOW_CLOUD="1",GEMINI_API_KEY="mock-only",
                    GEMINI_MODEL=gemini.DEFAULT).items():
        monkeypatch.setenv(k,v)
    mock = Mock()
    monkeypatch.setattr(gemini,"post",mock)
    return mock


def test_private_consent_multi_page_and_scope(transport):
    def reply(body):
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        assert set(data)=={"question","candidates"} and data["question"]==Q
        assert len(data["candidates"])==2
        spans=[]
        for item in data["candidates"]:
            assert set(item)=={"candidate_id","text"}
            spans.append(dict(candidate_id=item["candidate_id"],quote=item["text"].splitlines()[2]))
        return envelope(dict(status="answered",answer="ก่อนเดินทาง และภายใน 30 วันหลังสิ้นสุดการเดินทาง",evidence=spans))
    transport.side_effect=reply
    with TestClient(app.app,base_url="http://127.0.0.1",client=("127.0.0.1",1),
                    headers={"X-AskSarn":"local"}) as c:
        assert "Gemini" in c.get("/private").text
        def upload(path):
            return c.post("/private/files",content=path.read_bytes(),
                headers={"Content-Type":"application/pdf","X-Filename":path.name}).json()["id"]
        path="/private/files/"+upload(app.DEMO_PDF)
        upload(app.TRAINING_PDF)
        for consent in (False,"true",1):
            out=c.post(path,json=dict(question=Q,cloud_consent=consent)).json()
            assert out["cloud"]["diagnostics"]["error"]=="consent_required"
        c.post("/ask",json={"question":Q})
        transport.assert_not_called()
        out=c.post(path,json=dict(question=Q,cloud_consent=True)).json()["cloud"]
        assert out["status"]=="answered" and "ก่อนเดินทาง" in out["answer"]
        assert out["diagnostics"]["tokens"]["totalTokenCount"]==99
        assert {e["page_number"] for e in out["evidence"]}=={1,2}
        for e in out["evidence"]:
            assert e["citation"].endswith("#page="+str(e["page_number"]))
            assert c.get(e["citation"]).content==DOC.data
        transport.assert_called_once()


@pytest.mark.parametrize("value,error",[
    (dict(status="no_evidence",answer="",evidence=[]),None),
    (dict(status="no_evidence",answer="guess",evidence=[]),"invalid_response"),
    (dict(status="answered",answer="a",evidence=[]),"missing_support"),
    (dict(status="answered",answer="a",evidence=[dict(candidate_id="9",quote="x")]),"invalid_citation"),
    (dict(status="answered",answer="a",evidence=[dict(candidate_id="1",quote="invented")]),"invalid_citation"),
    (dict(status="answered",answer="a",evidence=[],page=1),"invalid_response"),
])
def test_validation(transport,value,error):
    transport.return_value=envelope(value)
    result=gemini.ask(Q,DOC,consent=True)
    assert result["diagnostics"]["error"]==error
    assert result["status"]==("error" if error else "no_evidence")
    assert not result["evidence"]


@pytest.mark.parametrize("response,error",[
    (TimeoutError(),"timeout"),(OSError(),"unavailable"),((429,b"daily quota"),"quota_exhausted"),
    ((429,b""),"rate_limit_or_quota"),((503,b""),"unavailable"),((200,b"bad"),"invalid_response"),
    ((200,b"{}"),"invalid_response"),
])
def test_errors(transport,response,error):
    if isinstance(response,Exception):
        transport.side_effect=response
    else:
        transport.return_value=response
    result=gemini.ask(Q,DOC,consent=True)
    assert result["status"]=="error" and result["diagnostics"]["error"]==error
    transport.assert_called_once()


def test_disabled(transport,monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    assert gemini.ask(Q,DOC,consent=True)["diagnostics"]["error"]=="missing_configuration"
    monkeypatch.delenv("ASKSARN_ALLOW_CLOUD")
    assert gemini.ask(Q,DOC,consent=True)["diagnostics"]["error"]=="cloud_disabled"
    transport.assert_not_called()


def test_plan_matches_d_and_resume(transport,tmp_path):
    rows,docs,config=gemini_run.plan()
    assert len(rows)==60
    transport.assert_not_called()
    transport.return_value=envelope(dict(status="no_evidence",answer="",evidence=[]))
    for _ in range(2):
        gemini_run.execute(tmp_path,rows[:1],docs,config,1)
    transport.assert_called_once()
    gemini_run.review(tmp_path,rows)
    gemini_run.review(tmp_path,rows)  # Reopen the existing review CSV.
    assert read(tmp_path/"summary.json")["requests"]==1
    assert "mock-only" not in (tmp_path/"config.json").read_text(encoding="utf8")


def test_rest_contract(monkeypatch):
    connection = Mock()
    monkeypatch.setattr(gemini, "HTTPSConnection", connection)
    monkeypatch.setenv("GEMINI_API_KEY", "mock-only")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test")
    response = connection.return_value.getresponse.return_value
    response.status = 200
    response.read.return_value = b"{}"
    body = gemini.payload(Q, {})
    assert gemini.post(body) == (200, b"{}")
    connection.assert_called_once_with("generativelanguage.googleapis.com", timeout=30)
    method, path, data, headers = connection.return_value.request.call_args.args
    assert (method, path) == ("POST", "/v1beta/models/gemini-test:generateContent")
    assert headers["x-goog-api-key"] == "mock-only"
    assert b"mock-only" not in data
    assert json.loads(data)["generationConfig"]["responseMimeType"] == "application/json"
    connection.return_value.close.assert_called_once()


def test_render_and_legacy_flag_cannot_enable_cloud(transport, monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    assert gemini.configuration_error() == "cloud_disabled"
    monkeypatch.delenv("RENDER")
    monkeypatch.delenv("ASKSARN_ANSWER_STRATEGY")
    monkeypatch.setenv("ASKSARN_ANSWER", "gemini")
    assert gemini.configuration_error() == "cloud_disabled"
    transport.assert_not_called()


def test_paraphrased_thai_leave_question(transport):
    doc = load(gemini_run.DATA / "pdf" / "leave.pdf")
    question = "ถ้าเป็นพนักงานประจำ จะพักร้อนได้ปีละกี่วัน"
    quote = "พนักงานประจำได้รับวันพักร้อน 12 วันทำงานต่อปี"

    def reply(body):
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        assert data["question"] == question
        page = next(p for p in data["candidates"] if quote in p["text"])
        return envelope(dict(status="answered", answer="ปีละ 12 วันทำงาน",
                             evidence=[dict(candidate_id=page["candidate_id"], quote=quote)]))

    transport.side_effect = reply
    result = gemini.ask(question, doc, consent=True)
    assert result["status"] == "answered"
    assert result["evidence"][0]["page_number"] == 1
    assert result["evidence"][0]["source_filename"] == "leave.pdf"


def test_retry_and_budget(transport, tmp_path, monkeypatch):
    rows, docs, config = gemini_run.plan()
    sleeps = []
    monkeypatch.setattr(gemini_run.time, "sleep", sleeps.append)
    transport.side_effect = [(429, b"busy", 45), envelope(
        dict(status="no_evidence", answer="", evidence=[]))]
    gemini_run.execute(tmp_path, rows, docs, config, 2)
    assert len(sleeps) == 1 and 44 < sleeps[0] <= 45
    path = tmp_path / (rows[0]["id"] + ".json")
    result = read(path)
    assert [a["status"] for a in result["attempts"]] == ["error", "no_evidence"]
    result["attempts"] += [{"status":"uncertain"}] * 63
    gemini_run.save(path, result)
    gemini_run.execute(tmp_path, rows, docs, config, 60)
    assert transport.call_count == 2


def test_daily_pause_and_local_config(transport, tmp_path, monkeypatch):
    folder = tmp_path / ".env"
    folder.mkdir()
    (folder / ".env").write_text("GEMINI_API_KEY=mock-only\nASKSARN_ALLOW_CLOUD=0")
    monkeypatch.delenv("GEMINI_API_KEY")
    gemini_run.load_local(tmp_path)
    rows, docs, config = gemini_run.plan()
    transport.return_value = (429, b"daily quota", 3600)
    gemini_run.execute(tmp_path, rows, docs, config, 60)
    gemini_run.execute(tmp_path, rows, docs, config, 60)
    transport.assert_called_once()
    gemini_run.review(tmp_path, rows)
    assert read(tmp_path/"summary.json")["outcomes"] == {"error":1, "not_run":59}


def test_private_switch_and_provider_failure(transport, monkeypatch):
    question = "พนักงานประจำได้พักร้อนปีละกี่วัน"
    pdf = gemini_run.DATA / "pdf" / "leave.pdf"
    with TestClient(app.app, base_url="http://127.0.0.1", client=("127.0.0.1",1),
                    headers={"X-AskSarn":"local"}) as client:
        client.get("/private").raise_for_status()
        uploaded = client.post("/private/files",content=pdf.read_bytes(),headers={
            "Content-Type":"application/pdf","X-Filename":pdf.name})
        path = "/private/files/" + uploaded.json()["id"]
        def ask():
            return client.post(path,json=dict(question=question,cloud_consent=True)).json()
        transport.side_effect = TimeoutError()
        assert ask()["cloud"]["diagnostics"]["error"] == "timeout"
        transport.side_effect = None
        transport.return_value = envelope(dict(status="no_evidence",answer="",evidence=[]))
        abstained = ask()
        assert abstained["cloud"]["status"] == "no_evidence" and not abstained["citation"]
        monkeypatch.setenv("ASKSARN_ALLOW_CLOUD","0")
        assert ask()["cloud"]["diagnostics"]["error"] == "cloud_disabled"
        monkeypatch.setenv("ASKSARN_ANSWER_STRATEGY","extractive")
        local = ask()
        assert "cloud" not in local and local["citation"].endswith("#page=1")
        assert client.get(local["citation"]).content == pdf.read_bytes()
        assert transport.call_count == 2
