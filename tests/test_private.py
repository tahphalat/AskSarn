from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter

import app
import private_upload as private

FILES = "/private/files"
QUESTION = {"question": "กลับจากเดินทางแล้วต้องยื่นเบิกภายในกี่วัน"}
TRAVEL = app.DEMO_PDF.read_bytes()
TRAINING = app.TRAINING_PDF.read_bytes()


def browser():
    return TestClient(app.app, base_url="http://127.0.0.1",
                      client=("127.0.0.1", 1234), headers={"x-asksarn": "local"})


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ASKSARN_PRIVATE", "1")
    monkeypatch.delenv("RENDER", raising=False)
    with browser() as c:
        assert c.get("/private").status_code == 200
        yield c


def upload(c, data=TRAVEL, name="same.pdf"):
    return c.post(FILES, content=data, headers={"Content-Type": "application/pdf", "X-Filename": name})


def generated(count, readable=True, encrypted=False):
    writer = PdfWriter()
    if readable:
        writer.add_page(PdfReader(BytesIO(TRAVEL)).pages[1])
    while len(writer.pages) < count:
        writer.add_blank_page(width=100, height=100)
    if encrypted:
        writer.encrypt("synthetic")
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def denied(c, path, pdf):
    assert c.get(pdf).status_code == 404
    assert c.post(path, json=QUESTION).status_code == 404
    assert c.delete(path).status_code == 404


def test_sessions_citations_and_delete(client):
    path = FILES + "/" + upload(client).json()["id"]
    doc, = client.get(FILES).json()
    assert "เดินทาง" in doc["preview"]
    result = client.post(path, json=QUESTION).json()
    assert "30 วัน" in result["answer"]["quote"]
    assert result["citation"] == doc["pdf"] + "#page=2"
    assert result["related"]["results"][0]["url"] == result["citation"]
    pdf = client.get(doc["pdf"])
    assert pdf.content == TRAVEL and pdf.headers["cache-control"] == "no-store"
    other = browser()  # share the running app, not the cookie
    other.get("/private")
    assert other.get(FILES).json() == []
    second = FILES + "/" + upload(other, TRAINING).json()["id"]
    hit = other.post(second, json={"question": "การเบิกค่าเดินทาง"}).json()
    assert "15 วัน" in hit["related"]["results"][0]["excerpt"]
    assert hit["citation"] is None
    denied(other, path, doc["pdf"])
    assert client.delete(path).is_success
    denied(client, path, doc["pdf"])
    assert len(other.get(FILES).json()) == 1
    other.close()


def test_limits_and_partial_coverage(client):
    padded = TRAVEL
    end = padded.rindex(b"%%EOF")
    padded = padded[:end] + b" " * (private.LIMIT-len(padded)) + padded[end:]
    assert upload(client, padded+b" ").status_code == 413
    assert upload(client, generated(51)).status_code == 422
    assert upload(client, generated(50)).is_success
    doc, = client.get(FILES).json()
    assert doc["pages"] == 50 and len(doc["warnings"]) == 49
    assert upload(client, padded).is_success
    assert upload(client).is_success
    assert upload(client).status_code == 409


def test_rejections_leave_nothing(client, monkeypatch):
    assert upload(client, name="bad.txt").status_code == 415
    for data in (b"bad", b"%PDF-broken%%EOF", generated(1, False), generated(1, encrypted=True)):
        assert upload(client, data).status_code == 422
    monkeypatch.setattr(private, "TIMEOUT", 0.001)
    assert upload(client).status_code == 408
    assert client.get(FILES).json() == []


def test_expiry_and_restart(client, monkeypatch):
    clock = [0]
    monkeypatch.setattr(private, "monotonic", lambda: clock[0])
    path = FILES + "/" + upload(client).json()["id"]
    doc, = client.get(FILES).json()
    clock[0] = 1800
    denied(client, path, doc["pdf"])
    assert not app.app.state.private.sessions
    client.get("/private")
    upload(client)
    cookie = client.cookies.get("asksarn")
    with browser() as restarted:
        restarted.cookies.set("asksarn", cookie, path="/private")
        assert restarted.get(FILES).status_code == 404


def test_default_off_and_render_override(monkeypatch):
    monkeypatch.delenv("ASKSARN_PRIVATE", raising=False)
    with browser() as c:
        assert c.get("/private").status_code == 404
        assert upload(c).status_code == 404
        monkeypatch.setenv("ASKSARN_PRIVATE", "1")
        assert upload(c, name="x.pdf").status_code == 404  # no session
        assert c.get("/private", headers={"host": "example.org"}).status_code == 404
        assert c.get("/private", headers={"origin": "https://example.org"}).status_code == 403
        monkeypatch.setenv("RENDER", "true")
        assert c.get("/private").status_code == 404


def test_partial_parser_error_retains_physical_number():
    from types import SimpleNamespace
    from ingest import extract_pages

    def broken():
        raise ValueError("unreadable")

    reader = SimpleNamespace(pages=[SimpleNamespace(extract_text=broken),
                                    SimpleNamespace(extract_text=lambda: "อ่านได้")])
    pages = list(extract_pages(reader, allow_partial=True))
    assert pages[0].text == "" and pages[1].page_number == 2
    with pytest.raises(ValueError):
        list(extract_pages(reader))


def test_sweep_removes_idle_only(client, monkeypatch):
    clock = [0]
    monkeypatch.setattr(private, "monotonic", lambda: clock[0])
    client.get("/private")
    upload(client)
    store = app.app.state.private
    clock[0] = 1799
    other = browser()
    other.get("/private")
    clock[0] = 1800
    store.clean()
    assert len(store.sessions) == 1
    assert client.get(FILES).status_code == 404
    assert other.get(FILES).json() == []
    other.close()


def test_image_only_and_content_free_logs(client, caplog):
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=100, height=100)
    image = DecodedStreamObject()
    image.set_data(bytes([128]))
    for key, value in {"Type": "/XObject", "Subtype": "/Image", "ColorSpace": "/DeviceGray",
                       "Width": 1, "Height": 1, "BitsPerComponent": 8}.items():
        image[NameObject("/" + key)] = (NameObject(value) if isinstance(value, str)
                                        else NumberObject(value))
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/XObject"): DictionaryObject({NameObject("/Im"): writer._add_object(image)})
    })
    content = DecodedStreamObject()
    content.set_data(b"q 100 0 0 100 0 0 cm /Im Do Q")
    page[NameObject("/Contents")] = writer._add_object(content)
    out = BytesIO()
    writer.write(out)
    caplog.set_level("INFO")
    assert upload(client, out.getvalue(), "private-marker.pdf").status_code == 422
    path = FILES + "/" + upload(client, name="private-marker.pdf").json()["id"]
    assert client.post(path, json={"question": "private-question"}).is_success
    assert "private-marker" not in caplog.text
    assert "private-question" not in caplog.text
    assert "ยื่นคำขอเบิก" not in caplog.text
