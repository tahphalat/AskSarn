"""Offline HTTPS integration check. Run python -m scripts.check_browser_upload."""
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import uvicorn
from pypdf import PdfReader, PdfWriter
from pypdf.actions import JavaScript
from pypdf.annotations import Link
from pypdf.generic import DictionaryObject, NameObject, ArrayObject, NumberObject

import app
import gemini


def provider(body, **kwargs):
    part, = body["contents"][0]["parts"]
    assert list(part) == ["text"]
    data = json.loads(part["text"])
    ocr = os.getenv("ASKSARN_BROWSER_OCR") == "1"
    topic = "รายงานการจัดส่งสินค้า" if ocr else "ราเม็งโชยุ"
    if isinstance(data, list):
        page = next(item for item in data if item["page"] == 3)
        assert topic in page["text"]
        claim = dict(page=3, quote=page["text"][:40], text=topic)
        proposal = dict(overview=claim, topics=[claim], questions=[dict(claim, text="กำหนดส่งวันไหน" if ocr else "ทำราเม็งโชยุอย่างไร")])
    else:
        doc = next(iter(app.app.state.beta.sessions.values())).doc
        third = next(r.page.text for r in doc.records if r.page.page_number == 3)
        hit = next(c for c in data["candidates"] if c["text"] == third[:4000])
        proposal = dict(status="answered", answer=topic, evidence=[
            dict(candidate_id=hit["candidate_id"], quote=hit["text"][:40])])
    return 200, json.dumps({"candidates":[{"finishReason":"STOP", "content":{
        "parts":[{"text":json.dumps(proposal)}]}}]}).encode()


def active_files(root):
    for kind in ("script", "link", "form"):
        writer = PdfWriter(clone_from="fixtures/pdf-local-thai-three-page.pdf")
        if kind == "script":
            writer.add_open_action(JavaScript("void 0"))
        elif kind == "link":
            writer.add_annotation(0, Link(rect=(0, 0, 40, 40), url="https://example.invalid/"))
        else:
            field = DictionaryObject({NameObject("/FT"): NameObject("/Tx"),
                                      NameObject("/Subtype"): NameObject("/Widget")})
            writer.root_object[NameObject("/AcroForm")] = DictionaryObject({
                NameObject("/Fields"): ArrayObject([writer._add_object(field)])})
        path = str(Path(root)/(kind+".pdf"))
        writer.write(path)
        yield path


def run_mode(root, require_invite, *, ocr=False, blind=None):
    with socket.socket() as sock:
        cert, key = [str(Path(root)/name) for name in ("cert.pem", "key.pem")]
        subprocess.run(["openssl", "req", "-newkey", "rsa:2048", "-x509", "-nodes", "-days", "1",
                        "-subj", "/CN=localhost", "-keyout", key, "-out", cert],
                       check=True, stderr=subprocess.DEVNULL)
        sock.bind(("127.0.0.1", 0))
        origin = "https://127.0.0.1:" + str(sock.getsockname()[1])
        with patch.dict(os.environ, ASKSARN_UPLOAD_BETA="1", ASKSARN_UPLOAD_HOSTED="1",
                        ASKSARN_BROWSER_OCR="1" if ocr else "0",
                        ASKSARN_UPLOAD_ORIGIN=origin, ASKSARN_UPLOAD_CODE="offline-code",
                        ASKSARN_UPLOAD_REQUIRE_INVITE="1" if require_invite else "0",
                        ASKSARN_ALLOW_CLOUD="1", ASKSARN_PUBLIC_GEMINI="1",
                        ASKSARN_PUBLIC_GEMINI_RPM="6", ASKSARN_PUBLIC_GEMINI_FULL_DOCUMENT="0",
                        ASKSARN_PUBLIC_GEMINI_SPAN_IDS="0", ASKSARN_PUBLIC_GEMINI_CLAIM_VERIFICATION="0",
                        GEMINI_MODEL=gemini.DEFAULT, GEMINI_API_KEY="offline-placeholder"), \
                patch.object(gemini, "HTTPSConnection", side_effect=AssertionError("network disabled")), \
                patch.object(gemini, "post", side_effect=provider) as calls:
            server = uvicorn.Server(uvicorn.Config(app.app, ssl_keyfile=key, ssl_certfile=cert,
                                                    log_level="warning", access_log=False))
            thread = threading.Thread(target=server.run, kwargs={"sockets":[sock]}, daemon=True)
            thread.start()
            try:
                for _ in range(200):
                    if server.started:
                        break
                    time.sleep(.05)
                assert server.started
                if ocr:
                    args = [str(blind.input), str(blind.out)] if blind and blind.input else []
                    six = Path(root) / "six.pdf"
                    if not args:
                        writer = PdfWriter()
                        scan = PdfReader("fixtures/ocr-dev/scan.pdf").pages[0]
                        for _ in range(6):
                            writer.add_page(scan)
                        writer.write(six)
                        oversized = PdfWriter(clone_from="fixtures/ocr-dev/scan.pdf")
                        image = next(iter(oversized.pages[0]["/Resources"]["/XObject"].values())).get_object()
                        image[NameObject("/Width")] = NumberObject(10000)
                        oversized.write(six.with_name("oversized.pdf"))
                    subprocess.run(["node", "scripts/check_browser_ocr.cjs", origin, str(six), *args],
                                   check=True, timeout=None if args else 180)
                    assert calls.call_count == (0 if args else 2)
                    return
                mode = "invite" if require_invite else "anonymous"
                files = list(active_files(root)) if require_invite else []
                subprocess.run(["node", "scripts/check_browser_upload.cjs", origin, mode, *files], check=True, timeout=120)
                assert calls.call_count == 2
                print(f"PASS {mode}: two provider calls, both mocked and text-only", flush=True)
            finally:
                server.should_exit = True
                thread.join(5)


def main():
    with tempfile.TemporaryDirectory() as root:
        for require_invite in (True, False):
            run_mode(root, require_invite)
        run_mode(root, True, ocr=True)


if __name__ == "__main__":
    main()
