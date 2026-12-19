import json

import pytest

import gemini
from catalog import index
from ingest import Page


@pytest.mark.parametrize("source,quote,expected", [
    ("exact text", "exact text", "exact text"),
    ("prefix a\r\nb suffix", "a\nb", "a\r\nb"),
    ("prefix words   here suffix", "words here", "words   here"),
    ("words here", "words   here", "words here"),
    ("ข้อความ ก\n้ และ", "ก้", "ก\n้"),
    ("cafe\u0301", "café", "cafe\u0301"),
    ("café", "cafe\u0301", "café"),
    ("cost 12.50 baht", "cost 1250 baht", None),
    ("cost 12.50 baht", "cost 12.50 USD", None),
    ("2026-01-02", "2026-02-01", None),
    ("only if approved", "if not approved", None),
    ("entry is not permitted", "entry is permitted", None),
    ("amount -12", "amount 12", None),
    ("line one\nline two", "line one line two", None),
    ("name\tvalue", "name value", None),
    ("A  12\nB  34", "A  34", None),
    ("word   here and word  here", "word here", None),
    ("ก\nข", "กข", None),
    ("quantity  12", "quantity 12", None),
    ("café", "invented", None),
])
def test_conservative_quote(source, quote, expected):
    assert gemini.verified_quote(source, quote) == expected


def mocked_reply(candidate_id, quote):
    proposal = dict(status="answered", answer="supported", evidence=[
        dict(candidate_id=candidate_id, quote=quote)])
    return 200, json.dumps({"candidates": [{"finishReason": "STOP", "content": {
        "parts": [{"text": json.dumps(proposal)}]}}]}).encode()


@pytest.fixture
def public(monkeypatch):
    monkeypatch.setenv("ASKSARN_ALLOW_CLOUD", "1")
    monkeypatch.setenv("ASKSARN_PUBLIC_GEMINI", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "offline-placeholder")
    monkeypatch.setenv("ASKSARN_PUBLIC_CONTEXT_PAGES", "3")
    monkeypatch.setattr(gemini, "HTTPSConnection", lambda *a, **k: pytest.fail("Network disabled"))


@pytest.mark.parametrize("candidate_id,quote,valid", [
    ("1", "searchable words here", True),
    ("1", "searchable words elsewhere", False),
    ("1", "words here other page", False),
    ("1", "foreign document", False),
    ("2", "searchable words here", False),
    ("1", "hidden after cutoff", False),
    ("999", "searchable words here", False),
])
def test_citation_is_bound_to_sent_candidate(public, monkeypatch, candidate_id, quote, valid):
    doc = index("sample.pdf", b"sample", [
        Page(1, "searchable words   here " + "x"*4100 + "hidden after cutoff"),
        Page(2, "other page")])
    def post(body, **kwargs):
        sent = json.loads(body["contents"][0]["parts"][0]["text"])["candidates"]
        assert sent[0]["text"].startswith("searchable words   here")
        assert len(sent[0]["text"]) == 4000
        return mocked_reply(candidate_id, quote)
    monkeypatch.setattr(gemini, "post", post)
    result = gemini.ask("searchable words here", doc, consent=True, public=True)
    if valid:
        assert result["evidence"][0]["quote"] == "searchable words   here"
        assert result["evidence"][0]["page_number"] == 1
        assert result["evidence"][0]["candidate_id"] == "1"
    else:
        assert result["status"] == "error"
        assert result["diagnostics"]["error"] == "invalid_citation"


@pytest.mark.parametrize("limit", ["3", "5", "7", "invalid"])
def test_expansion_budget_and_legacy_prefix(public, monkeypatch, limit):
    monkeypatch.setenv("ASKSARN_PUBLIC_CONTEXT_PAGES", limit)
    doc = index("sample.pdf", b"sample", [
        Page(i, "searchable evidence " + str(i) + "x"*2300) for i in range(1, 9)])
    legacy = gemini.candidates("searchable", doc.records)
    selected = gemini.public_candidates("searchable", doc.records)
    assert selected[:3] == legacy
    assert len(selected) <= (int(limit) if limit.isdigit() else 3)
    payload = gemini.payload("searchable", {str(i):hit for i,hit in enumerate(selected,1)}, public=True)
    texts = json.loads(payload["contents"][0]["parts"][0]["text"])["candidates"]
    assert sum(len(item["text"]) for item in texts) <= 12000
    assert all(len(item["text"]) <= 4000 for item in texts)
    assert all(hit.source_filename == doc.filename for hit in selected)


def test_wrapped_table_quote_from_live_rejection():
    source = ("C01 ถึงกำหนดขจัดตะกรันตามตัวนับ\n"
              "ปริมาตร 45 ลิตร\n"
              "ทำขั้นตอนหน้า 7 เครื่องยังชงได้ระหว่างที่แจ้งเตือน")
    assert gemini.verified_quote(source, source.replace("\n", " ")) is None
    assert gemini.verified_quote(source, source) == source
    assert gemini.verified_quote(source, "ปริมาตร 45 ลิตร") == "ปริมาตร 45 ลิตร"
    assert gemini.verified_quote(source, "ปริมาตร 54 ลิตร") is None
