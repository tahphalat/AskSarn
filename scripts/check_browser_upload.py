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
from pypdf import PdfWriter
from pypdf.actions import JavaScript
from pypdf.annotations import Link
from pypdf.generic import DictionaryObject, NameObject, ArrayObject

import app
import gemini


def provider(body, **kwargs):
    part, = body["contents"][0]["parts"]
    assert list(part) == ["text"]
    data = json.loads(part["text"])
    if isinstance(data, list):
        page = next(item for item in data if item["page"] == 3)
        assert "ราเม็งโชยุ" in page["text"]
        claim = dict(page=3, quote=page["text"][:40], text="ราเม็งโชยุ")
        proposal = dict(overview=claim, topics=[claim], questions=[dict(claim, text="ทำราเม็งโชยุอย่างไร")])
    else:
        doc = next(iter(app.app.state.beta.sessions.values())).doc
        third = next(r.page.text for r in doc.records if r.page.page_number == 3)
        hit = next(c for c in data["candidates"] if c["text"] == third[:4000])
        proposal = dict(status="answered", answer="ราเม็งโชยุ", evidence=[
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


def run_mode(root, require_invite):
    with socket.socket() as sock:
        cert, key = [str(Path(root)/name) for name in ("cert.pem", "key.pem")]
        subprocess.run(["openssl", "req", "-newkey", "rsa:2048", "-x509", "-nodes", "-days", "1",
                        "-subj", "/CN=localhost", "-keyout", key, "-out", cert],
                       check=True, stderr=subprocess.DEVNULL)
        sock.bind(("127.0.0.1", 0))
        origin = "https://127.0.0.1:" + str(sock.getsockname()[1])
        with patch.dict(os.environ, ASKSARN_UPLOAD_BETA="1", ASKSARN_UPLOAD_HOSTED="1",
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
                mode = "invite" if require_invite else "anonymous"
                if not require_invite:
                    # Reject one structured response, then allow grounded fallback and retry.
                    def fail_first(body, **kwargs):
                        if calls.call_count == 1:
                            part, = body["contents"][0]["parts"]
                            assert list(part) == ["text"] and isinstance(json.loads(part["text"]), list)
                            return 200, b"{}"
                        return provider(body, **kwargs)
                    calls.side_effect = fail_first
                files = list(active_files(root)) if require_invite else []
                subprocess.run(["node", "scripts/check_browser_upload.cjs", origin, mode, *files], check=True, timeout=120)
                assert calls.call_count == (2 if require_invite else 4)
                print(f"PASS {mode}: {calls.call_count} provider calls, all mocked and text-only", flush=True)
                if require_invite:
                    from tests.english_fixture import english_pdf, english_provider

                    lab = Path(root) / "lab.pdf"
                    lab.write_bytes(english_pdf())
                    calls.reset_mock()
                    calls.side_effect = english_provider
                    subprocess.run(["node", "scripts/check_browser_english.cjs", origin, str(lab)],
                                   check=True, timeout=90)
                    assert calls.call_count == 4
            finally:
                server.should_exit = True
                thread.join(5)


def main():
    with tempfile.TemporaryDirectory() as root:
        for require_invite in (True, False):
            run_mode(root, require_invite)


if __name__ == "__main__":
    main()
