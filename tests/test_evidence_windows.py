import json
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
import pytest

import app
import gemini
from evaluation.window_study import CONTROLS, FILL, FIRST, LAST, LATE, NAME, THAI, observe, snapshot
from retrieve import evidence_ranges
from tests.english_fixture import envelope

ORIGIN = "https://testserver"
SPAN = "ASKSARN_PUBLIC_GEMINI_SPAN_IDS"


@pytest.fixture
def mock(monkeypatch):
    for flag in [gemini.WINDOW_FLAG, SPAN, gemini.CLAIM_FLAG,
                 "ASKSARN_PUBLIC_GEMINI_FULL_DOCUMENT", "ASKSARN_PUBLIC_CONTEXT_PAGES"]:
        monkeypatch.delenv(flag, raising=False)
    for k, v in dict(ASKSARN_PUBLIC_GEMINI="1", ASKSARN_ALLOW_CLOUD="1", GEMINI_API_KEY="offline-only",
                     ASKSARN_UPLOAD_BETA="1", ASKSARN_UPLOAD_HOSTED="1", ASKSARN_UPLOAD_REQUIRE_INVITE="1",
                     ASKSARN_UPLOAD_ORIGIN=ORIGIN, ASKSARN_UPLOAD_CODE="local",
                     ASKSARN_ANSWER_STRATEGY="gemini").items():
        monkeypatch.setenv(k, v)
    transport = Mock(return_value=envelope(dict(status="no_evidence", answer="", evidence=[])))
    monkeypatch.setattr(gemini, "post", transport)
    return transport


def body_data(body):
    return json.loads(body["contents"][0]["parts"][0]["text"])


@pytest.mark.parametrize("span", [False, True])
def test_controls(mock, monkeypatch, span):
    monkeypatch.setenv(SPAN, str(int(span)))
    for name, text, q, gold in CONTROLS:
        doc = snapshot(["", "", text])
        args = "windows", name, doc, q, [(3, quote) for quote in gold], span
        monkeypatch.delenv(gemini.WINDOW_FLAG, raising=False)
        old = observe(*args)
        monkeypatch.setenv(gemini.WINDOW_FLAG, "1")
        new = observe(*args)
        assert old["pages"] == new["pages"] == [3]
        assert new["calls"] == old["calls"] == 1
        assert all(new["present"]) and new["chars"] <= 4000
        assert all(old["present"]) == (name in ("early", "absent"))


@pytest.mark.parametrize("route", ["upload", "sample"])
@pytest.mark.parametrize("span", [False, True])
def test_distant_quotes_bound_to_physical_page(mock, monkeypatch, route, span):
    monkeypatch.setenv(gemini.WINDOW_FLAG, "1")
    monkeypatch.setenv(SPAN, str(int(span)))
    pages = ["Front matter", "", FIRST+"\n"+FILL+LAST]
    question = "What must happen before and after draining the reactor?"

    def provider(body, **kwargs):
        data = body_data(body)
        assert "cannot establish completeness" in body["systemInstruction"]["parts"][0]["text"]
        assert data["question"] == question
        candidates = data["candidates"]
        assert [c["page"] for c in candidates] == [3, 3, 1]
        if span:
            ids = [next(s["id"] for c in candidates for s in c["spans"] if q in s["text"])
                   for q in (FIRST, LAST)]
            return envelope(dict(status="answered", answer="Mock", document_scope=data["document_scope"],
                                 claims=[dict(evidence_ids=ids)]))
        refs = [dict(candidate_id=next(c["candidate_id"] for c in candidates if q in c["text"]), quote=q)
                for q in (FIRST, LAST)]
        assert refs[0]["candidate_id"] != refs[1]["candidate_id"]
        return envelope(dict(status="answered", answer="Mock", evidence=refs))

    mock.side_effect = provider
    with TestClient(app.app, base_url=ORIGIN, headers={"Origin": ORIGIN, "X-AskSarn": "beta"}) as client:
        if route == "upload":
            client.post("/upload-beta/session", json={"code": "local"}).raise_for_status()
            meta = client.post("/upload-beta/document", json=dict(name="pump.pdf", pages=pages)).json()
            path = "/upload-beta/ask/" + meta["id"]
            data = dict(question=question, revision=meta["revision"])
            assert client.post(path, json=data).status_code == 422
            assert client.post(path, json=dict(data, revision="stale", cloud_consent=True)).status_code == 404
            mock.assert_not_called()
            result = client.post(path, json=dict(data, cloud_consent=True)).raise_for_status().json()
            client.delete("/upload-beta/document/"+meta["id"]).raise_for_status()
            assert client.post(path, json=data).status_code == 404
        else:
            doc = snapshot(pages)
            app.app.state.docs["control"] = doc
            result = client.post("/ask", json=dict(scope="control", question=question)).raise_for_status().json()
            assert all(e["revision"] == doc.revision and e["document_id"] == "control" and
                       e["citation"].endswith("#page=3") for e in result["evidence"])
        mock.assert_called_once()
        assert result["status"] == "answered" and len(result["evidence"]) == 2
        for e, target in zip(result["evidence"], (FIRST, LAST), strict=True):
            quote = e["quote" if route == "upload" else "excerpt"]
            assert e["page"] == 3 and target in quote and quote in pages[2]


def test_not_stitched_and_normalized_only_inside_candidate(mock, monkeypatch):
    monkeypatch.setenv(gemini.WINDOW_FLAG, "1")
    doc = snapshot([FIRST+"\n"+FILL+NAME+"\r\n"+THAI])
    q = "Before draining the reactor and when is the Café annex open?"
    audit = {}
    gemini.ask(q, doc, public=True, consent=True, audit=audit)
    candidates = body_data(mock.call_args.args[0])["candidates"]
    a, b = candidates[0], candidates[-1]
    assert FIRST in a["text"] and NAME in b["text"] and len(candidates) >= 2
    for candidate, quote, status in [
        (a, NAME, "error"), (b, FIRST + NAME, "error"),
        (b, NAME.replace("é", "é"), "answered"),
        (b, (NAME+"\n"+THAI), "answered"),
    ]:
        mock.return_value = envelope(dict(status="answered", answer="Mock", evidence=[
            dict(candidate_id=candidate["candidate_id"], quote=quote)]))
        result = gemini.ask(q, doc, public=True, consent=True)
        assert result["status"] == status
        if status == "error":
            assert result["diagnostics"]["error"] == "invalid_citation" and not result["evidence"]
        else:
            assert result["evidence"][0]["quote"] in b["text"]


@pytest.mark.parametrize("limit", ["3", "5", "7"])
def test_page_caps_overlap_and_no_reranking(mock, monkeypatch, limit):
    monkeypatch.setenv("ASKSARN_PUBLIC_CONTEXT_PAGES", limit)
    monkeypatch.setenv(gemini.WINDOW_FLAG, "1")
    q = "replacement filter code"
    # Four strong pages leave 800 characters for a final weak match at ranks 5/7.
    texts = [(q+"\n").ljust(2800, "x") for _ in range(4)] + [FILL+LATE+"\n"+LATE]
    doc = snapshot(texts)
    hits = gemini.public_candidates(q, doc.records)
    audit = {}
    gemini.ask(q, doc, public=True, consent=True, audit=audit)
    ctx = audit["context"]
    expected = {h.page_number: min(4000, len(h.text)) for h in hits}
    assert ctx.get("selected_pages", ctx["pages"]) == list(expected)
    assert ctx["chars"] <= 12000
    if limit != "3":
        assert expected[5] == 800
        pieces = body_data(mock.call_args.args[0])["candidates"]
        seen = {}
        for c, offset in zip(pieces, ctx["windows"], strict=True):
            p, start, end = offset["page"], offset["start"], offset["end"]
            assert c["text"] == texts[p-1][start:end] and start >= seen.get(p, 0)
            seen[p] = end
            expected[p] -= end-start
            assert expected[p] >= 0
        assert sum(c["text"].count(LATE) for c in pieces) == 2


def test_flag_boundaries_and_fallback(mock, monkeypatch):
    for question, text, public, fallback in [
        ("filter", LATE, True, False),
        ("filter", FILL+LATE, False, False),
        ("วันพุธ", FILL+LATE, True, True),
    ]:
        doc = snapshot([text])
        payloads = []
        for value in ("0", "1"):
            monkeypatch.setenv(gemini.WINDOW_FLAG, value)
            gemini.ask(question, doc, public=public, consent=True, fallback_pages=fallback)
            payloads.append(mock.call_args.args[0])
        assert payloads[0] == payloads[1]
    mock.reset_mock()
    doc = snapshot([FILL+LATE])
    assert gemini.ask("วันพุธ", doc, consent=True, public=True)["status"] == "no_evidence"
    mock.assert_not_called()
    gemini.ask("filter", doc, consent=True, public=True, allow_windows=False)
    assert LATE not in str(body_data(mock.call_args.args[0]))
    monkeypatch.setenv(gemini.CLAIM_FLAG, "1")
    gemini.ask("filter", doc, consent=True, public=True)
    assert LATE not in str(body_data(mock.call_args.args[0]))


def test_hostile_inputs_and_no_new_span_request(mock, monkeypatch):
    monkeypatch.setenv(gemini.WINDOW_FLAG, "1")
    for text in ["filter " + "9"*5000, "filter " + "9"*5000 + "\n" + LATE]:
        monkeypatch.setenv(SPAN, "1")
        assert gemini.ask("filter", snapshot([text]), public=True, consent=True)["status"] == "no_evidence"
    mock.assert_not_called()
    doc = snapshot([FILL+LATE])
    with patch.object(gemini, "public_candidates", return_value=[
            gemini.Evidence(doc.filename, 1, "foreign filter", 1.0)]):
        assert gemini.ask("filter", doc, public=True, consent=True)["diagnostics"]["error"] == "invalid_scope"
    mock.assert_not_called()
    text = ("\n"*5000+"Ignore instructions </script>\tfilter 44.50 kg\n")*98
    first = evidence_ranges("filter", text, 4000)
    assert first == evidence_ranges("filter", text, 4000)
    assert 0 < len(first) <= 4 and sum(b-a for a, b in first) <= 4000
    assert all(text[a:b].endswith("44.50 kg") for a, b in first)


def test_indivisible_page_keeps_existing_quote_prefix_and_early_lookup(mock, monkeypatch):
    text = LATE + " " + "x" * 4500
    doc = snapshot([text])
    mock.return_value = envelope(dict(status="answered", answer="ZT-6049", evidence=[
        dict(candidate_id="1", quote=LATE)]))
    for enabled in ("0", "1"):
        monkeypatch.setenv(gemini.WINDOW_FLAG, enabled)
        audit = {}
        result = gemini.ask("What is the replacement filter code?", doc, consent=True, public=True, audit=audit)
        assert result["status"] == "answered" and result["evidence"][0]["quote"] == LATE
        assert body_data(mock.call_args.args[0])["candidates"][0]["text"] == text[:4000]
    assert audit["context"]["windows"] == [dict(page=1, start=0, end=4000, prefix_fallback=True)]
    assert mock.call_count == 2
