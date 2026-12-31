"""Synthetic native PDF and deterministic transport for offline language checks."""
import json
from io import BytesIO
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject

PAGES = [
    "Lab access requests must be received by 14:30 on Thursday. Requests are handled by the Facilities Desk.",
    "Guest Wi-Fi requests must be received by 11:00 on Friday. Guest Wi-Fi is handled by the IT Desk.",
]
QUESTIONS = [
    "When is the cutoff to apply for access to the lab?",
    "Who handles guest Wi-Fi requests?",
    "What is the fee for lab access?",
]


def english_pdf():
    writer = PdfWriter()
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    for text in PAGES:
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 10 Tf 32 720 Td ({text}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def envelope(proposal):
    part = {"text": json.dumps(proposal)}
    return 200, json.dumps({"candidates": [{"finishReason": "STOP", "content": {"parts": [part]}}]}).encode()


def english_provider(body, **kwargs):
    part, = body["contents"][0]["parts"]
    assert list(part) == ["text"]
    data = json.loads(part["text"])
    prompt = " ".join(body["systemInstruction"]["parts"][0]["text"].split())
    if isinstance(data, list):
        assert data == [{"page": i, "text": t} for i, t in enumerate(PAGES, 1)]
        assert "English overview" in prompt and "English example questions" in prompt
        claim = dict(text="Lab access deadlines", page=1, quote=PAGES[0])
        return envelope(dict(overview=claim, topics=[claim],
                             questions=[dict(claim, text=QUESTIONS[0])]))
    assert "English questions in natural English" in prompt
    assert "original language" in prompt
    i = QUESTIONS.index(data["question"])
    assert {c["text"] for c in data["candidates"]} == set(PAGES)
    if i == 2:
        return envelope(dict(status="no_evidence", answer="", evidence=[]))
    hit = data["candidates"][0]
    assert hit["text"] == PAGES[i]
    answer = ["Apply by 14:30 on Thursday.", "The IT Desk handles guest Wi-Fi requests."][i]
    return envelope(dict(status="answered", answer=answer,
                         evidence=[dict(candidate_id=hit["candidate_id"], quote=hit["text"])]))
