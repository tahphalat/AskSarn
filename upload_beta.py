"""Restricted, memory-only public upload beta. Single-process deployment."""
import asyncio
import json
import os
import re
import secrets
import subprocess
import sys
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from time import monotonic
from urllib.parse import unquote
from weakref import WeakValueDictionary

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

import gemini
import discovery
import ocr_assets
import private_upload as private
import public_gemini

router = APIRouter(prefix="/upload-beta")
TTL = 900
MAX_SESSIONS = 16
MAX_BYTES = 20 * 1024 * 1024
MAX_REQUESTS = 4
MAX_SESSION_CALLS = 10
MAX_ANONYMOUS_SESSIONS_PER_ADDRESS = 3
ANONYMOUS_GENERATION_KEY = "upload-beta:anonymous"


@dataclass
class Session:
    last: float
    anonymous_address: str | None = None
    document_id: str | None = None
    doc: object = None
    cloud_consent: bool = False
    calls: int = 0


class BetaStore:
    def __init__(self):
        self.sessions = {}
        # Count a deleted snapshot while an in-flight question still holds it.
        # The accounting itself must never keep a document alive.
        self.snapshots = WeakValueDictionary()
        self.inflight = 0
        self.uploads = 0
        self.requests = 0
        self.reserved = 0
        self.login_hits = []
        self.anonymous_calls = {}

    def clean(self):
        now = monotonic()
        for token, session in list(self.sessions.items()):
            if now - session.last >= TTL:
                del self.sessions[token]
        for address, hits in list(self.anonymous_calls.items()):
            recent = [t for t in hits if now - t < TTL]
            if recent:
                self.anonymous_calls[address] = recent
            else:
                del self.anonymous_calls[address]

    def charge_question(self, session):
        if self.requests >= MAX_REQUESTS or session.calls >= MAX_SESSION_CALLS:
            raise HTTPException(429, "ถึงขีดจำกัดคำขอ")
        if session.anonymous_address is not None:
            hits = self.anonymous_calls.setdefault(session.anonymous_address, [])
            if len(hits) >= MAX_SESSION_CALLS:
                raise HTTPException(429, "ถึงขีดจำกัดคำขอ")
            hits.append(monotonic())
        self.requests += 1
        session.calls += 1

    async def sweep(self):
        while True:
            await asyncio.sleep(30)
            self.clean()


def enabled():
    return os.getenv("ASKSARN_UPLOAD_BETA") == "1"


def hosted():
    return bool(os.getenv("RENDER")) or os.getenv("ASKSARN_UPLOAD_HOSTED") == "1"


def ocr_enabled():
    return enabled() and hosted() and os.getenv("ASKSARN_BROWSER_OCR") == "1"


def invite_required():
    mode = os.getenv("ASKSARN_UPLOAD_REQUIRE_INVITE", "1")
    if mode == "1":
        return True
    if mode == "0" and hosted():
        return False
    return None


def boundary(request):
    if not enabled():
        raise HTTPException(404)
    invite = invite_required()
    if invite is None:
        raise HTTPException(503, "Invalid upload invite configuration")
    origin = request.headers.get("origin")
    expected = os.getenv("ASKSARN_UPLOAD_ORIGIN") or str(request.base_url).rstrip("/")
    if hosted() and not os.getenv("ASKSARN_UPLOAD_ORIGIN"):
        raise HTTPException(503, "Hosted origin is required")
    if request.method != "GET" and (origin != expected or request.headers.get("x-asksarn") != "beta"):
        raise HTTPException(403, "Invalid origin")
    # The configured origin also appears in the frame CSP.
    if hosted() and not re.fullmatch(r"https://(?:[a-zA-Z0-9.-]+|\[[a-fA-F0-9:]+\])(?::[0-9]{1,5})?", expected):
        raise HTTPException(503, "Hosted origin must use HTTPS")
    # Render redirects HTTP at its edge, which then forwards over plain HTTP.
    if hosted() and not os.getenv("RENDER") and request.url.scheme != "https":
        raise HTTPException(403, "HTTPS is required")
    return invite


def current(request):
    invite = boundary(request)
    store = request.app.state.beta
    store.clean()
    token = request.cookies.get("asksarn_beta")
    session = store.sessions.get(token)
    if not session or invite != (session.anonymous_address is None):
        raise HTTPException(401, "เซสชันหมดอายุ กรุณาเริ่มเซสชันใหม่")
    session.last = monotonic()
    return store, token, session


def owned(request, key, revision=None):
    store, token, session = current(request)
    if session.doc is None or session.document_id != key or (revision and session.doc.revision != revision):
        raise HTTPException(404, "ไม่พบเอกสารในเซสชันนี้")
    return store, token, session, session.doc


async def read_body(request, limit):
    data = bytearray()
    try:
        async with asyncio.timeout(20):
            async for chunk in request.stream():
                if len(data) + len(chunk) > limit:
                    raise HTTPException(413, "ไฟล์หรือคำขอมีขนาดใหญ่เกินกำหนด")
                data.extend(chunk)
    except TimeoutError:
        raise HTTPException(408, "อัปโหลดใช้เวลานานเกินกำหนด") from None
    return bytes(data)


def strict_json(data):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError
        return result

    try:
        return json.loads(data.decode("utf8"), object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise HTTPException(422, "ข้อมูลไม่ถูกต้อง") from None


def readable(text):
    return all(c in "\t\n\r" or (c.isprintable() and c != "�") for c in text)


def snapshot_bytes(doc):
    # Count both representations, including wide Python strings. Allow space
    # for discovery's 11 claims of <=300 chars and <=4000-char source slices.
    return (sys.getsizeof(doc.page_sources) + sys.getsizeof(doc.data) + sys.getsizeof(doc.filename)
            + sum(sys.getsizeof(record.page.text) for record in doc.records)
            + sum(map(sys.getsizeof, doc.warnings)) + 192 * 1024)


def check_json_shape(data):
    # Reject excessive containers and members BEFORE json.loads builds them.
    # One object, one array, and one optional scalar provenance field.
    # Skip escapes and quoted punctuation. The JSON decoder validates syntax.
    comma_limit = 51 if ocr_enabled() else 50
    quoted = False
    containers = commas = 0
    for token in re.finditer(rb'\\.|["{\[,]', data):
        char = token[0]
        if char == b'"':
            quoted = not quoted
        elif not quoted:
            if char == b',':
                commas += 1
            else:
                containers += 1
            if containers > 2 or commas > comma_limit:
                raise HTTPException(422, "ข้อมูลเอกสารไม่ถูกต้อง")


def text_document(data):
    from catalog import index
    from ingest import Page

    check_json_shape(data)
    payload = strict_json(data)
    keys = {"name", "pages"}
    if ocr_enabled() and isinstance(payload, dict) and "sources" in payload:
        keys.add("sources")
    if not isinstance(payload, dict) or payload.keys() != keys:
        raise HTTPException(422, "ข้อมูลเอกสารไม่ถูกต้อง")
    name, pages = payload["name"], payload["pages"]
    if (not isinstance(name, str) or not 5 <= len(name) <= 160 or name != name.strip()
            or not name.lower().endswith(".pdf") or not name.isprintable()
            or not readable(name) or any(c in name for c in '/\\:*?"<>|')
            or not any(c.isalnum() for c in name[:-4])):
        raise HTTPException(422, "ชื่อไฟล์ PDF ไม่ถูกต้อง")
    if (not isinstance(pages, list) or not 1 <= len(pages) <= 50
            or not all(isinstance(t, str) for t in pages)
            or sum(map(len, pages)) > 500_000 or not all(map(readable, pages))
            or not any(c.isalnum() for text in pages for c in text)):
        raise HTTPException(422, "ไม่พบข้อความที่อ่านได้หรือเกินขีดจำกัด")
    # Page provenance is a browser declaration, never proof of transcription.
    if "sources" in payload:
        sources = payload["sources"]
        if (not isinstance(sources, str) or len(sources) != len(pages)
                or set(sources) - set("NOBSF") or sources.count("O") + sources.count("F") > 5
                or any((not text.strip() if kind in "NO" else text != "")
                       for kind, text in zip(sources, pages))
                or any(kind == "O" and (len(text) > 100000 or not any(c.isalnum() for c in text))
                       for kind, text in zip(sources, pages))):
            raise HTTPException(422, "ข้อมูลแหล่งที่มาของหน้าไม่ถูกต้อง")
    # Bound pathological combining sequences before downstream normalization.
    for text in pages:
        marks = 0
        for char in text:
            marks = marks + 1 if unicodedata.category(char).startswith("M") else 0
            if marks > 64:
                raise HTTPException(422, "ข้อความไม่ถูกต้อง")
    snapshot = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    doc = index(name, snapshot, [Page(i, t) for i, t in enumerate(pages, 1)])
    doc.page_sources = payload.get("sources", "")
    return doc


@router.get("/ocr-local/{asset}")
async def ocr_asset(asset: str, request: Request):
    boundary(request)
    if not ocr_enabled():
        raise HTTPException(404)
    return ocr_assets.asset(asset)


@router.get("/pdf-local/{asset}")
async def pdf_asset(asset: str, request: Request):
    boundary(request)
    if not hosted() or asset not in {"frame.html", "frame.mjs", "pdf.min.mjs", "pdf.worker.classic.js", "viewer.mjs"}:
        raise HTTPException(404)
    headers = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}
    if asset == "frame.html":
        origin = os.environ["ASKSARN_UPLOAD_ORIGIN"]
        headers["Content-Security-Policy"] = (
            f"default-src 'none'; script-src {origin}/upload-beta/pdf-local/ blob:; "
            "worker-src blob:; connect-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox allow-scripts")
    elif asset in {"frame.mjs", "pdf.min.mjs"}:
        headers["Access-Control-Allow-Origin"] = "*"
    return FileResponse(private.ROOT / "pdf-local" / asset, headers=headers,
                        media_type="text/html" if asset == "frame.html" else "text/javascript")


@router.get("")
async def screen(request: Request):
    boundary(request)
    if hosted():
        return RedirectResponse("/#upload")
    return HTMLResponse((private.ROOT / "upload_beta.html").read_text(encoding="utf8"),
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                 "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY"})


@router.post("/session")
async def login(request: Request):
    invite = boundary(request)
    store = request.app.state.beta
    store.clean()
    now = monotonic()
    store.login_hits = [t for t in store.login_hits if now-t < 60]
    if len(store.login_hits) >= 20:
        raise HTTPException(429, "กรุณาลองใหม่ภายหลัง")
    store.login_hits.append(now)
    address = None
    if invite:
        secret = os.getenv("ASKSARN_UPLOAD_CODE", "")
        if not secret.strip():
            raise HTTPException(503, "ยังไม่เปิดรับรหัสเชิญ")
        payload = strict_json(await read_body(request, 1024))
        code = payload.get("code") if isinstance(payload, dict) and payload.keys() == {"code"} else None
        if (not isinstance(code, str) or not code.isprintable()
                or not secrets.compare_digest(code.encode(), secret.encode())):
            raise HTTPException(403, "รหัสเชิญไม่ถูกต้อง")
    else:
        if request.headers.get("content-type") != "application/json" or "content-encoding" in request.headers:
            raise HTTPException(415, "ชนิดข้อมูลไม่ถูกต้อง")
        if strict_json(await read_body(request, 1024)) != {}:
            raise HTTPException(422, "ข้อมูลไม่ถูกต้อง")
        address = public_gemini.client_key(request)
    store.clean()
    token = request.cookies.get("asksarn_beta")
    session = store.sessions.get(token)
    if not invite and session is not None and session.anonymous_address is not None:
        session.last = monotonic()
    else:
        if (len(store.sessions) >= MAX_SESSIONS or (address is not None and
                sum(s.anonymous_address == address for s in store.sessions.values()) >= MAX_ANONYMOUS_SESSIONS_PER_ADDRESS)):
            raise HTTPException(429, "เซสชันเต็ม กรุณาลองใหม่ภายหลัง")
        token = secrets.token_urlsafe(32)
        store.sessions[token] = Session(monotonic(), anonymous_address=address)
    response = JSONResponse({"expires_in": TTL})
    response.set_cookie("asksarn_beta", token, httponly=True, secure=hosted(),
                        samesite="strict", path="/upload-beta")
    return response


@router.get("/document")
async def metadata(request: Request):
    _, _, session = current(request)
    doc = session.doc
    if doc is None:
        return {"document": None, "expires_in": TTL}
    key = session.document_id
    return {"document": {"id": key, "name": doc.filename, "revision": doc.revision,
                         "pages": doc.page_count, "size": len(doc.data),
                         "cloud_consent": session.cloud_consent,
                         **({"sources": doc.page_sources} if doc.page_sources else {}),
                         **({} if hosted() else {"download": f"/upload-beta/files/{key}/{doc.revision}"}),
                         "suggestions": discovery_result(doc, key, doc.discovery)["suggestions"] if doc.discovery else []},
            "expires_in": TTL}


@router.post("/document")
async def upload(request: Request):
    store, token, session = current(request)
    if session.doc is not None:
        raise HTTPException(409, "กรุณาลบเอกสารเดิมก่อน")
    browser = hosted()
    expected = "application/json" if browser else "application/pdf"
    if request.headers.get("content-type") != expected or "content-encoding" in request.headers:
        raise HTTPException(415, "ชนิดข้อมูลไม่ถูกต้อง")
    used = (sum(snapshot_bytes(doc) for doc in store.snapshots.values()) if browser else
            sum(len(s.doc.data) for s in store.sessions.values() if s.doc))
    if store.uploads >= 1 or store.reserved + used + private.LIMIT > MAX_BYTES:
        raise HTTPException(429, "พื้นที่อัปโหลดเต็ม")
    store.uploads += 1
    store.reserved += private.LIMIT
    try:
        data = await read_body(request, private.LIMIT)
        if browser:
            doc = await run_in_threadpool(text_document, data)
        else:
            name = unquote(request.headers.get("x-filename", "uploaded.pdf"))
            if (not name.lower().endswith(".pdf") or len(name) > 160 or not name.isprintable()
                    or "/" in name or chr(92) in name):
                raise HTTPException(415, "ชื่อไฟล์ PDF ไม่ถูกต้อง")
            if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
                raise HTTPException(422, "รูปแบบ PDF ไม่สมบูรณ์")
            doc = await run_in_threadpool(parse_worker, data, name)
        store.clean()
        if store.sessions.get(token) is not session or session.doc is not None:
            raise HTTPException(401, "เซสชันหมดอายุ")
        if browser and snapshot_bytes(doc) > store.reserved:
            raise HTTPException(413, "ข้อมูลเอกสารเกินกำหนด")
        session.doc = doc
        session.document_id = secrets.token_urlsafe(24)
        session.cloud_consent = False
        if browser:
            store.snapshots[session.document_id] = doc
        return {"id": session.document_id, "revision": doc.revision}
    finally:
        store.uploads -= 1
        store.reserved -= private.LIMIT


def parse_worker(data, filename):
    # Local beta only. Hosted sessions never invoke a PDF parser.
    command = [sys.executable, "-B", str(private.ROOT / "pdf_worker.py")]
    environment = {key: os.environ[key] for key in ("PATH", "SystemRoot", "WINDIR")
                   if key in os.environ}
    try:
        result = subprocess.run(command, input=data, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env=environment,
                                timeout=private.TIMEOUT, check=True)
        output = json.loads(result.stdout)
        if "error" in output:
            raise HTTPException(422, output["error"])
        from ingest import Page
        from catalog import index
        return index(filename, data, [Page(i, t) for i, t in enumerate(output["pages"], 1)])
    except subprocess.TimeoutExpired:
        raise HTTPException(408, "อ่าน PDF เกินเวลาที่กำหนด") from None
    except (OSError, ValueError, subprocess.SubprocessError, KeyError):
        raise HTTPException(422, "อ่าน PDF ไม่สำเร็จ กรุณาใช้ PDF ที่เลือกข้อความได้") from None


@router.delete("/document/{key}")
async def delete(key: str, request: Request):
    _, _, session, _ = owned(request, key)
    session.doc = session.document_id = None
    session.cloud_consent = False
    return {"deleted": True}


@router.get("/files/{key}/{revision}")
async def download(key: str, revision: str, request: Request):
    if hosted():
        raise HTTPException(404)
    _, _, _, doc = owned(request, key, revision)
    return Response(doc.data, media_type="application/octet-stream", headers={
        "Content-Disposition": 'attachment; filename="uploaded.pdf"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox",
    })


@router.post("/ask/{key}")
async def ask(key: str, request: Request):
    store, token, session, doc = owned(request, key)
    try:
        payload = strict_json(await read_body(request, 4096))
        question = payload["question"].strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(422, "กรุณาระบุคำถาม") from None
    if hosted() and payload.keys() - {"question", "revision", "cloud_consent"}:
        raise HTTPException(422, "ข้อมูลคำถามไม่ถูกต้อง")
    if payload.get("revision", None if hosted() else doc.revision) != doc.revision:
        raise HTTPException(404, "Document revision changed")
    if not readable(question) or not 1 <= len(question) <= 300:
        raise HTTPException(422, "กรุณาระบุคำถาม")

    def require_current():
        if (store.sessions.get(token) is not session or session.doc is not doc
                or monotonic() - session.last >= TTL):
            raise HTTPException(404, "เอกสารถูกลบหรือเซสชันหมดอายุ")

    limiter = request.app.state.public_limiter
    generation_key = token if session.anonymous_address is None else ANONYMOUS_GENERATION_KEY

    @contextmanager
    def discovery_generation():
        with limiter.generation(generation_key):
            require_current()
            yield

    require_current()
    if "cloud_consent" in payload:
        if payload["cloud_consent"] is not True:
            raise HTTPException(422, "กรุณายินยอมส่งข้อมูลไป Google")
        session.cloud_consent = True
    if not session.cloud_consent:
        raise HTTPException(422, "กรุณายินยอมส่งข้อมูลไป Google")
    is_discovery = discovery.matches(question)
    if is_discovery and doc.discovery is not None:
        return discovery_result(doc, key, doc.discovery)
    if not public_gemini.ready():
        raise HTTPException(503, "Gemini ยังไม่พร้อม")
    store.charge_question(session)
    try:
        try:
            if is_discovery:
                proposal = await run_in_threadpool(discovery.get, doc, public=True, consent=True,
                                                   generation=discovery_generation())
                if proposal is None:
                    require_current()
                    # Some PDFs cannot yield the stricter discovery schema. Use
                    # the normal grounded answer path with an explicit request.
                    result = await run_in_threadpool(
                        gemini.ask, "จากเอกสารนี้ ช่วยสรุปหัวข้อสำคัญและยกตัวอย่างคำถามที่ตอบได้จากเอกสาร",
                        doc, consent=True, public=True, fallback_pages=True,
                        generation=limiter.generation(generation_key), before_send=require_current)
            else:
                result = await run_in_threadpool(gemini.ask, question, doc, consent=True, public=True,
                                                 fallback_pages=True, generation=limiter.generation(generation_key),
                                                 before_send=require_current)
        except public_gemini.LimitError as error:
            raise HTTPException(429, "ถึงขีดจำกัด Gemini", headers={"Retry-After": str(error.retry_after)}) from None
        store.clean()
        require_current()
        if is_discovery and proposal is not None:
            return discovery_result(doc, key, proposal)
        if result["status"] == "error":
            raise HTTPException(503, "Gemini ไม่พร้อมใช้งานชั่วคราว")
        if is_discovery and result["status"] != "answered":
            raise HTTPException(503, "Gemini ยังสร้างคำถามแนะนำที่ตรวจสอบหลักฐานได้ไม่สำเร็จ กรุณาลองอีกครั้ง")
        url = f"/upload-beta/files/{key}/{doc.revision}"
        return {"status": result["status"], "answer": result["answer"],
                "evidence": [{"page": e["page_number"], "quote": e["quote"],
                              **source_info(doc, e["page_number"]),
                              **({} if hosted() else {"download": url})} for e in result["evidence"]]}
    finally:
        store.requests -= 1


def source_info(doc, page):
    return {"source": doc.page_sources[page-1]} if doc.page_sources else {}


def discovery_result(doc, key, proposal):
    result = discovery.response(doc, key, proposal, prefix="/upload-beta/files")
    result["evidence"] = [dict(page=e["page"], quote=e["excerpt"], download=e["pdf"])
                          for e in result["evidence"]]
    if hosted():
        for item in result["suggestions"]:
            item.pop("url", None)
            item.update(source_info(doc, item["page"]))
        for item in result["evidence"]:
            item.pop("download")
            item.update(source_info(doc, item["page"]))
    return result
