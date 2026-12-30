import json
from unittest.mock import Mock

import pytest

import gemini
import public_gemini
from catalog import index
from ingest import Page
from retrieve import PageRecord


SPAN_FLAG = "ASKSARN_PUBLIC_GEMINI_SPAN_IDS"
FULL_FLAG = "ASKSARN_PUBLIC_GEMINI_FULL_DOCUMENT"
QUESTION = "ต้องขออนุมัติเดินทางเมื่อไร"
FIRST = "ต้องขออนุมัติเดินทางก่อนออกจากสำนักงาน"
SIGNATURE = "ให้หัวหน้าทีมลงนามในแบบฟอร์ม"
RECORD = "เก็บสำเนาหนังสือขออนุมัติเดินทาง"
PAGE_ONE = f"{FIRST}\nหมายเหตุสำหรับผู้ตรวจ\n{SIGNATURE}"


def document(texts=(PAGE_ONE, RECORD), filename="synthetic.pdf"):
    return index(filename, "\n".join(texts).encode(), [
        Page(number, text) for number, text in enumerate(texts, 1)
    ])


def envelope(proposal):
    return 200, json.dumps({
        "candidates": [{
            "finishReason": "STOP",
            "content": {"parts": [{"text": json.dumps(proposal)}]},
        }],
    }).encode()


def request_data(body):
    return json.loads(body["contents"][0]["parts"][0]["text"])


def request_candidates(body):
    return request_data(body)["candidates"]


def request_scope(body):
    return request_data(body)["document_scope"]


def span_texts(body):
    return [
        span["text"]
        for candidate in request_candidates(body)
        for span in candidate["spans"]
    ]


def span_id_for(body, needle):
    return next(
        span["id"]
        for candidate in request_candidates(body)
        for span in candidate["spans"]
        if needle in span["text"]
    )


def proposal(scope, *evidence_ids, answer="คำตอบจากเอกสาร"):
    return dict(status="answered", document_scope=scope, answer=answer, claims=[
        dict(evidence_ids=list(ids)) for ids in evidence_ids
    ])


def abstain(body, **_kwargs):
    return envelope(dict(status="no_evidence", document_scope=request_scope(body),
                         answer="", claims=[]))


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv(FULL_FLAG, raising=False)
    for key, value in {
        SPAN_FLAG: "1",
        "ASKSARN_PUBLIC_GEMINI": "1",
        "ASKSARN_ALLOW_CLOUD": "1",
        "ASKSARN_ANSWER_STRATEGY": "gemini",
        "GEMINI_API_KEY": "mock-only",
        "GEMINI_MODEL": gemini.DEFAULT,
    }.items():
        monkeypatch.setenv(key, value)
    mock = Mock(side_effect=abstain)
    monkeypatch.setattr(gemini, "post", mock)
    return mock


def test_server_keeps_natural_answer_and_resolves_selected_spans(transport):
    doc = document()
    selected = {}
    natural = "ต้องขออนุมัติก่อนออกจากสำนักงาน แล้วเก็บสำเนาไว้"

    def respond(body, **_kwargs):
        candidates = request_candidates(body)
        assert all(set(candidate) == {"candidate_id", "page", "spans"}
                   for candidate in candidates)
        spans = [span for candidate in candidates for span in candidate["spans"]]
        assert all(set(span) == {"id", "text"} for span in spans)
        assert len({span["id"] for span in spans}) == len(spans)
        assert all(span["text"] in doc.records[candidate["page"] - 1].page.text
                   for candidate in candidates for span in candidate["spans"])
        scope = request_scope(body)
        schema = body["generationConfig"]["responseJsonSchema"]
        assert set(schema["required"]) == {
            "status", "document_scope", "answer", "claims"}
        selected["scope"] = scope
        return envelope(proposal(scope, (span_id_for(body, RECORD),
                                         span_id_for(body, FIRST)), answer=natural))

    transport.side_effect = respond
    limiter = public_gemini.PublicLimiter()
    result = public_gemini.answer(QUESTION, doc, "scope", limiter, "test")

    assert selected["scope"]
    assert result["status"] == "answered"
    assert result["answer"] == natural
    assert result["quote"] == natural
    assert result["answer"] != f"{PAGE_ONE}\n{RECORD}"
    assert [(item["page"], item["excerpt"]) for item in result["evidence"]] == [
        (1, PAGE_ONE), (2, RECORD)
    ]
    for item in result["evidence"]:
        assert item["document_id"] == "scope"
        assert item["filename"] == doc.filename
        assert item["citation"] == f"/documents/scope/{doc.revision}#page={item['page']}"
    assert limiter.total == 1
    transport.assert_called_once()


def test_chunks_are_contiguous_source_slices_and_never_stitched(transport):
    long_page = FIRST + "\n" + "\n".join(
        f"{'ก' * 180} ตอนที่ {number}" for number in range(1, 6))
    doc = document((long_page,))
    chunks = gemini._page_chunks(long_page)
    assert len(chunks) > 1 and "".join(chunks) != long_page
    for chunk in chunks:
        assert chunk in long_page

    def respond(body, **_kwargs):
        ids = [span["id"] for candidate in request_candidates(body)
               for span in candidate["spans"]]
        return envelope(proposal(request_scope(body), (ids[0], ids[1])))

    transport.side_effect = respond
    result = gemini.ask(QUESTION, doc, consent=True, public=True)

    assert result["status"] == "answered"
    assert result["answer"] == "คำตอบจากเอกสาร"
    assert [item["quote"] for item in result["evidence"]] == chunks[:2]
    assert len(result["evidence"]) == 2
    assert all(item["quote"] in long_page for item in result["evidence"])
    transport.assert_called_once()


def test_explanatory_abstention_is_discarded_safely(transport):
    explanation = "ไม่พบข้อมูลที่ตอบคำถามนี้ในเอกสาร"

    def respond(body, **_kwargs):
        return envelope(dict(status="no_evidence", document_scope=request_scope(body),
                             answer=explanation, claims=[]))

    transport.side_effect = respond
    limiter = public_gemini.PublicLimiter()
    result = public_gemini.answer(QUESTION, document(), "scope", limiter, "test")

    assert result == dict(status="no_evidence", quote=None, source_filename=None,
                          page_number=None, answer="", evidence=[], mode="gemini")
    assert limiter.total == 1
    transport.assert_called_once()


def test_compound_qualified_matches_are_present_and_prompted(transport, monkeypatch):
    qualified = "น้ำมันรำข้าวสำหรับทอด 450 มล."
    exact = "น้ำมันรำข้าว 7 มล."
    doc = document((f"สูตรอาหาร\n{exact}\n{qualified}",))
    monkeypatch.setenv(FULL_FLAG, "1")
    captured = {}

    def respond(body, **_kwargs):
        captured["prompt"] = body["systemInstruction"]["parts"][0]["text"]
        captured["spans"] = span_texts(body)
        return envelope(dict(status="no_evidence", document_scope=request_scope(body),
                             answer="", claims=[]))

    transport.side_effect = respond
    result = gemini.ask(QUESTION, doc, consent=True, public=True)

    assert result["status"] == "no_evidence"
    assert exact in captured["spans"][0] and qualified in captured["spans"][0]
    prompt = " ".join(captured["prompt"].split())
    assert "additional qualifiers" in prompt
    assert "do not drop a matching entry" in prompt
    assert "explanatory abstention text is discarded" in prompt


def test_contents_spans_remain_available_for_toc_questions(transport):
    toc = "เมนูอาหาร สารบัญ\nข้าวผัด 4\nต้มยำ 6\nวิธีอ่านเล่มนี้"
    doc = document((toc, PAGE_ONE, RECORD))
    question = "มีเมนูอะไรบ้างในสารบัญ"
    natural = "สารบัญมีข้าวผัดและต้มยำ"

    def respond(body, **_kwargs):
        assert toc in span_texts(body)
        return envelope(proposal(request_scope(body),
                                 span_id_for(body, "ข้าวผัด"), answer=natural))

    transport.side_effect = respond
    result = gemini.ask(question, doc, consent=True, public=True)

    assert result["status"] == "answered"
    assert result["answer"] == natural
    assert result["evidence"][0]["page_number"] == 1
    assert "ข้าวผัด 4" in result["evidence"][0]["quote"]
    transport.assert_called_once()


def test_table_pages_with_unit_header_stay_whole_within_limit():
    rows = "\n".join(f"รายการที่ {number} 100 90" for number in range(1, 41))
    table = f"รายงาน\nหน่วย: ล้านบาท\n{rows}"
    assert 500 < len(table) <= gemini.SPAN_TABLE_CHARS
    assert gemini._page_chunks(table) == [table]

    oversized = table + "\n" + "\n".join(
        f"รายการเพิ่มเติม {number} 100 90" for number in range(1, 31))
    assert len(oversized) > gemini.SPAN_TABLE_CHARS
    assert len(gemini._page_chunks(oversized)) > 1


@pytest.mark.parametrize("invalid", [
    "invented_id",
    "duplicate_id",
    "extra_proposal_field",
    "extra_claim_text",
    "missing_answer",
    "blank_answer",
    "empty_answered_claims",
    "empty_evidence_ids",
    "abstention_with_claims",
    "wrong_scope",
    "missing_scope",
    "abstention_with_wrong_scope",
])
def test_span_response_rejects_unverifiable_claims(transport, invalid):
    def malformed(body, **_kwargs):
        scope = request_scope(body)
        first = span_id_for(body, FIRST)
        valid = proposal(scope, (first,))
        proposals = {
            "invented_id": proposal(scope, (first, "invented")),
            "duplicate_id": proposal(scope, (first, first)),
            "extra_proposal_field": dict(valid, quote="ข้อความเกิน"),
            "extra_claim_text": dict(status="answered", document_scope=scope,
                                     answer="คำตอบ", claims=[
                                         dict(evidence_ids=[first], text="เพิ่มเติม")
                                     ]),
            "missing_answer": {key: value for key, value in valid.items()
                               if key != "answer"},
            "blank_answer": dict(valid, answer="  "),
            "empty_answered_claims": proposal(scope),
            "empty_evidence_ids": proposal(scope, ()),
            "abstention_with_claims": dict(valid, status="no_evidence", answer=""),
            "wrong_scope": proposal("000000000000", (first,)),
            "missing_scope": {key: value for key, value in valid.items()
                              if key != "document_scope"},
            "abstention_with_wrong_scope": dict(
                status="no_evidence", document_scope="000000000000",
                answer="", claims=[]),
        }
        return envelope(proposals[invalid])

    transport.side_effect = malformed
    result = gemini.ask(QUESTION, document(), consent=True, public=True)
    assert result["status"] == "error" and result["diagnostics"]["error"]
    assert result["answer"] == "" and result["evidence"] == []
    transport.assert_called_once()


@pytest.mark.parametrize("filename", ["foreign.pdf", "synthetic.pdf"])
def test_span_ids_cannot_be_replayed_from_a_different_document_revision(transport, filename):
    foreign_doc = document((PAGE_ONE, "ตรวจสอบเอกสารอื่น"), filename)
    gemini.ask(QUESTION, foreign_doc, consent=True, public=True)
    foreign_body = transport.call_args.args[0]
    foreign_id = span_id_for(foreign_body, FIRST)
    foreign_scope = request_scope(foreign_body)
    transport.reset_mock()

    def respond(body, **_kwargs):
        assert foreign_scope != request_scope(body)
        return envelope(proposal(foreign_scope, (foreign_id,)))

    transport.side_effect = respond
    result = gemini.ask(QUESTION, document(), consent=True, public=True)
    assert result["status"] == "error"
    assert result["diagnostics"]["error"] == "invalid_scope"
    assert result["answer"] == "" and result["evidence"] == []
    transport.assert_called_once()


def test_span_context_rejects_foreign_page_records_before_transport(transport, monkeypatch):
    monkeypatch.setenv(FULL_FLAG, "1")
    doc = document()
    doc.records[1] = PageRecord("foreign.pdf", doc.records[1].page)
    result = gemini.ask(QUESTION, doc, consent=True, public=True)
    assert result["status"] == "error" and result["diagnostics"]["error"] == "invalid_scope"
    transport.assert_not_called()


def test_full_document_eligibility_is_independent_of_span_mode(transport, monkeypatch):
    texts = (PAGE_ONE, RECORD, "กรอกแบบฟอร์มขออนุมัติเดินทาง", "สวัสดิการประจำปี")
    doc = document(texts)
    ranked = gemini.ask(QUESTION, doc, consent=True, public=True)
    assert ranked["status"] == "no_evidence"
    assert len(request_candidates(transport.call_args.args[0])) == 3
    assert texts[3] not in "\n".join(span_texts(transport.call_args.args[0]))
    transport.reset_mock()

    monkeypatch.setenv(FULL_FLAG, "1")
    full = gemini.ask(QUESTION, doc, consent=True, public=True)
    assert full["status"] == "no_evidence"
    assert full["answer"] == "" and full["evidence"] == []
    transport.assert_called_once()
    assert len(request_candidates(transport.call_args.args[0])) == 4
    assert texts[3] in "\n".join(span_texts(transport.call_args.args[0]))


def test_span_id_from_page_outside_current_context_is_rejected(transport, monkeypatch):
    omitted = "สวัสดิการประจำปี"
    doc = document((PAGE_ONE, RECORD, "กรอกแบบฟอร์มขออนุมัติเดินทาง", omitted))
    monkeypatch.setenv(FULL_FLAG, "1")
    gemini.ask(QUESTION, doc, consent=True, public=True)
    omitted_body = transport.call_args.args[0]
    omitted_id = span_id_for(omitted_body, omitted)
    scope = request_scope(omitted_body)
    transport.reset_mock()

    monkeypatch.delenv(FULL_FLAG)
    transport.side_effect = lambda body, **_kwargs: envelope(proposal(scope, (omitted_id,)))
    result = gemini.ask(QUESTION, doc, consent=True, public=True)
    assert omitted not in "\n".join(span_texts(transport.call_args.args[0]))
    assert result["status"] == "error"
    assert result["diagnostics"]["error"] == "invalid_citation"
    assert result["answer"] == "" and result["evidence"] == []
    transport.assert_called_once()


def test_oversized_page_falls_back_with_only_public_clipped_spans(transport, monkeypatch):
    monkeypatch.setenv(FULL_FLAG, "1")
    partial = "เงื่อนไขต้องมีตอนจบ"
    hidden = "ข้อความที่อยู่นอกเพดาน"
    text = f"{FIRST}\n{partial}".ljust(4000, "ก") + hidden
    doc = document((text, RECORD))

    def respond(body, **_kwargs):
        sent = "\n".join(span_texts(body))
        assert FIRST in sent and RECORD in sent
        assert partial not in sent and hidden not in sent and "ก" * 20 not in sent
        return envelope(proposal(request_scope(body), (span_id_for(body, FIRST),)))

    transport.side_effect = respond
    audit = {}
    result = gemini.ask(QUESTION, doc, consent=True, public=True, audit=audit)
    assert audit["context"]["strategy"] == "ranked"
    assert result["status"] == "answered"
    assert all(item["quote"] in text[:4000] for item in result["evidence"])
    transport.assert_called_once()


def test_span_mode_abstains_without_provider_call_if_only_line_is_clipped(transport):
    doc = document((QUESTION.ljust(4001, "ก"),))
    result = gemini.ask(QUESTION, doc, consent=True, public=True)
    assert result["status"] == "no_evidence"
    assert result["answer"] == "" and result["evidence"] == []
    transport.assert_not_called()


@pytest.mark.parametrize("flag,public", [(None, True), ("0", True), ("1", False)])
def test_literal_quote_path_is_preserved_when_span_mode_is_inactive(
        transport, monkeypatch, flag, public):
    if flag is None:
        monkeypatch.delenv(SPAN_FLAG)
    else:
        monkeypatch.setenv(SPAN_FLAG, flag)

    def respond(body, **_kwargs):
        sent = request_candidates(body)
        assert all(set(candidate) == {"candidate_id", "text"} for candidate in sent)
        source = next(candidate for candidate in sent if candidate["text"] == PAGE_ONE)
        schema = body["generationConfig"]["responseJsonSchema"]
        assert set(schema["required"]) == {"status", "answer", "evidence"}
        return envelope(dict(status="answered", answer="ก่อนเดินทาง", evidence=[
            dict(candidate_id=source["candidate_id"], quote=FIRST),
        ]))

    transport.side_effect = respond
    result = gemini.ask(QUESTION, document(), consent=True, public=public)
    assert result["status"] == "answered" and result["answer"] == "ก่อนเดินทาง"
    assert result["evidence"][0]["quote"] == FIRST
    transport.assert_called_once()
