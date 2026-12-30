import json
from unittest.mock import Mock

import pytest

import gemini
import public_gemini
from catalog import index
from ingest import Page
from retrieve import PageRecord, retrieve


QUESTION = "ต้องขออนุมัติเดินทางเมื่อไร"
NO_OVERLAP = "เซ็นยังไง"
FLAG = "ASKSARN_PUBLIC_GEMINI_FULL_DOCUMENT"
FILENAME = "synthetic.pdf"
MULTILINE_QUOTE = "ก่อนเริ่มดำเนินการ\nให้หัวหน้าทีมลงนาม"
PAGE_TEXTS = [
    "ต้องขออนุมัติเดินทางก่อนออกจากสำนักงาน",
    "กรอกแบบฟอร์มขออนุมัติเดินทางล่วงหน้า",
    "เก็บสำเนาหนังสือขออนุมัติเดินทาง",
    MULTILINE_QUOTE,
]


def document(texts=PAGE_TEXTS):
    return index(FILENAME, b"synthetic fixture", [
        Page(number, text) for number, text in enumerate(texts, 1)
    ])


def reply(status, *, answer="", evidence=()):
    proposal = json.dumps(dict(status=status, answer=answer, evidence=list(evidence)))
    return 200, json.dumps({
        "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": proposal}]}}]
    }).encode()


def sent_candidates(transport):
    transport.assert_called_once()
    body = transport.call_args.args[0]
    return json.loads(body["contents"][0]["parts"][0]["text"])["candidates"]


def ranked_candidates(doc, *, public=True):
    return [
        dict(candidate_id=str(number), text=hit.text[:4000] if public else hit.text)
        for number, hit in enumerate(gemini.candidates(QUESTION, doc.records), 1)
    ]


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv(FLAG, raising=False)
    for key, value in dict(ASKSARN_PUBLIC_GEMINI="1", ASKSARN_ALLOW_CLOUD="1",
                           ASKSARN_ANSWER_STRATEGY="gemini", GEMINI_API_KEY="mock-only",
                           GEMINI_MODEL=gemini.DEFAULT).items():
        monkeypatch.setenv(key, value)
    mock = Mock(return_value=reply("no_evidence"))
    monkeypatch.setattr(gemini, "post", mock)
    return mock


@pytest.mark.parametrize("flag,public", [(None, True), ("0", True), ("1", False)])
def test_ranked_context_remains_the_default_and_private_behavior(transport, monkeypatch, flag, public):
    if flag is not None:
        monkeypatch.setenv(FLAG, flag)
    doc = document()
    result = gemini.ask(QUESTION, doc, consent=True, public=public)
    assert result["status"] == "no_evidence"
    assert len(ranked_candidates(doc)) == 3
    assert sent_candidates(transport) == ranked_candidates(doc, public=public)


def test_full_context_uses_physical_order_on_zero_hit_and_links_to_source(transport, monkeypatch):
    monkeypatch.setenv(FLAG, "1")
    doc = document()
    doc.records.reverse()
    assert gemini.candidates(NO_OVERLAP, doc.records) == []
    transport.return_value = reply(
        "answered", answer="ให้หัวหน้าทีมลงนามก่อนเริ่มดำเนินการ",
        evidence=[dict(candidate_id="4", quote=MULTILINE_QUOTE)],
    )

    limiter = public_gemini.PublicLimiter()
    result = public_gemini.answer(NO_OVERLAP, doc, "sample", limiter, "test")
    assert sent_candidates(transport) == [
        dict(candidate_id=str(number), text=text) for number, text in enumerate(PAGE_TEXTS, 1)
    ]
    assert result["status"] == "answered"
    assert limiter.total == 1
    citation, = result["evidence"]
    assert citation["document_id"] == "sample"
    assert citation["filename"] == FILENAME
    assert citation["excerpt"] == MULTILINE_QUOTE
    assert citation["citation"] == f"/documents/sample/{doc.revision}#page=4"


def test_full_context_keeps_top_seven_prefix_and_appends_pages_in_physical_order(
        transport, monkeypatch):
    monkeypatch.setenv(FLAG, "1")
    texts = [f"{QUESTION} ข้อกำหนด หมวดที่ {number}" for number in range(1, 9)]
    doc = document([*texts, QUESTION, "วิธีเก็บเอกสารต้นฉบับ"])
    doc.records.reverse()
    prefix = retrieve(QUESTION, doc.records, min_score=0)[:7]
    assert len(prefix) == 7 and prefix[0].page_number == 9
    prefix_numbers = [hit.page_number for hit in prefix]
    remaining = [number for number in range(1, 11) if number not in prefix_numbers]
    by_page = {record.page.page_number: record.page.text for record in doc.records}

    result = gemini.ask(QUESTION, doc, consent=True, public=True)

    assert result["status"] == "no_evidence"
    assert [item["text"] for item in sent_candidates(transport)] == [
        by_page[number] for number in prefix_numbers + remaining
    ]


@pytest.mark.parametrize("lengths,full", [
    pytest.param((4000, 3000, 3000, 2000), True, id="within-both-limits"),
    pytest.param((4000, 3000, 3000, 2001), False, id="over-total-limit"),
    pytest.param((4001, 3000, 3000, 1000), False, id="over-page-limit"),
])
def test_context_budget_includes_only_whole_pages(transport, monkeypatch, lengths, full):
    monkeypatch.setenv(FLAG, "1")
    texts = [text.ljust(length, "ก") for text, length in zip(PAGE_TEXTS, lengths, strict=True)]
    doc = document(texts)
    result = gemini.ask(QUESTION, doc, consent=True, public=True)
    assert result["status"] == "no_evidence"
    candidates = sent_candidates(transport)
    if full:
        assert sorted(item["text"] for item in candidates) == sorted(texts)
    else:
        assert candidates == ranked_candidates(doc)


@pytest.mark.parametrize("unreadable", [" ", "อักขระเสีย \ufffd"])
def test_unreadable_pdf_page_falls_back_to_ranked_context(transport, monkeypatch, unreadable):
    monkeypatch.setenv(FLAG, "1")
    doc = document([*PAGE_TEXTS, unreadable])
    assert len(doc.warnings) == 1
    result = gemini.ask(QUESTION, doc, consent=True, public=True)
    assert result["status"] == "no_evidence"
    assert sent_candidates(transport) == ranked_candidates(doc)


def test_incomplete_page_numbers_fall_back_to_ranked_context(transport, monkeypatch):
    monkeypatch.setenv(FLAG, "1")
    doc = document()
    doc.records.pop(1)
    assert not doc.warnings
    result = gemini.ask(QUESTION, doc, consent=True, public=True)
    assert result["status"] == "no_evidence"
    assert sent_candidates(transport) == ranked_candidates(doc)


@pytest.mark.parametrize("question", [QUESTION, NO_OVERLAP])
def test_foreign_page_cannot_be_sent_in_full_context(transport, monkeypatch, question):
    monkeypatch.setenv(FLAG, "1")
    doc = document()
    doc.records[-1] = PageRecord("foreign.pdf", doc.records[-1].page)
    result = gemini.ask(question, doc, consent=True, public=True)
    assert result["status"] == "error"
    assert result["diagnostics"]["error"] == "invalid_scope"
    transport.assert_not_called()


@pytest.mark.parametrize("candidate_id,quote", [
    ("4", MULTILINE_QUOTE.replace("\n", " ")),
    ("4", "ก่อนเริ่มดำเนินการ ... ลงนาม"),
    ("2", MULTILINE_QUOTE),
])
def test_full_context_rejects_nonliteral_or_wrong_page_citations(
        transport, monkeypatch, candidate_id, quote):
    monkeypatch.setenv(FLAG, "1")
    transport.return_value = reply(
        "answered", answer="ให้หัวหน้าทีมลงนามก่อนเริ่มดำเนินการ",
        evidence=[dict(candidate_id=candidate_id, quote=quote)],
    )
    result = gemini.ask(QUESTION, document(), consent=True, public=True)
    assert result["status"] == "error"
    assert result["diagnostics"]["error"] == "invalid_citation"
    assert result["evidence"] == []
    transport.assert_called_once()


def test_full_context_preserves_empty_abstentions(transport, monkeypatch):
    monkeypatch.setenv(FLAG, "1")
    result = gemini.ask(NO_OVERLAP, document(), consent=True, public=True)
    assert len(sent_candidates(transport)) == 4
    assert result["status"] == "no_evidence"
    assert result["answer"] == ""
    assert result["evidence"] == []


@pytest.mark.parametrize("full_document", [False, True])
def test_ranked_context_skips_provider_when_query_has_no_overlap(
        transport, monkeypatch, full_document):
    monkeypatch.setenv(FLAG, "1" if full_document else "0")
    doc = document([*PAGE_TEXTS, ""])
    result = gemini.ask(NO_OVERLAP, doc, consent=True, public=True)
    assert result["status"] == "no_evidence"
    assert result["answer"] == ""
    assert result["evidence"] == []
    transport.assert_not_called()


def test_ranked_fallback_rejects_citation_beyond_text_sent(transport, monkeypatch):
    monkeypatch.setenv(FLAG, "1")
    hidden_quote = "ข้อมูลหลังขีดจำกัด"
    doc = document([QUESTION.ljust(4000, "ก") + hidden_quote])
    transport.return_value = reply(
        "answered", answer=hidden_quote,
        evidence=[dict(candidate_id="1", quote=hidden_quote)],
    )
    result = gemini.ask(QUESTION, doc, consent=True, public=True)
    assert result["status"] == "error"
    assert result["diagnostics"]["error"] == "invalid_citation"
    assert sent_candidates(transport) == ranked_candidates(doc)
