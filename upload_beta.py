"""Restricted, memory-only public upload beta. Single-process deployment."""
import asyncio
import json
import os
import secrets
import shutil
import subprocess
import sys
from dataclasses import dataclass
from time import monotonic
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

import gemini
import discovery
import private_upload as private
import public_gemini

router = APIRouter(prefix="/upload-beta")
TTL = 900
MAX_SESSIONS = 16
MAX_BYTES = 20 * 1024 * 1024
MAX_REQUESTS = 4


@dataclass
class Session:
    last: float
    document_id: str | None = None
    doc: object = None
    calls: int = 0


class BetaStore:
    def __init__(self):
        self.sessions = {}
        self.inflight = 0
        self.uploads = 0
        self.requests = 0
        self.reserved = 0
        self.login_hits = []

    def clean(self):
        now = monotonic()
        for token, session in list(self.sessions.items()):
            if now - session.last >= TTL:
                del self.sessions[token]

    async def sweep(self):
        while True:
            await asyncio.sleep(30)
            self.clean()


def enabled():
    return os.getenv("ASKSARN_UPLOAD_BETA") == "1"


def hosted():
    return bool(os.getenv("RENDER")) or os.getenv("ASKSARN_UPLOAD_HOSTED") == "1"


def sandbox_command():
    """Hosted parsing needs isolated mounts, network, PID and user namespaces."""
    return ["bwrap", "--unshare-all", "--die-with-parent", "--new-session",
            "--ro-bind", "/usr", "/usr", "--ro-bind", "/lib", "/lib",
            "--ro-bind-try", "/lib64", "/lib64", "--proc", "/proc", "--dev", "/dev",
            "--tmpfs", "/tmp", "--dir", "/work",
            "--ro-bind", str(private.ROOT / "pdf_worker.py"), "/work/pdf_worker.py",
            "--ro-bind", str(private.ROOT / "ingest.py"), "/work/ingest.py",
            "--chdir", "/work"]


def isolated():
    if not hosted():
        return True
    if os.getenv("ASKSARN_UPLOAD_SANDBOX_READY") != "1":
        return False
    if sys.platform != "linux" or not shutil.which("bwrap"):
        return False
    try:
        result = subprocess.run([*sandbox_command(), sys.executable, "-B", "-c",
                                 "import pypdf, ingest; import os; assert not os.path.exists('/app')"],
                                timeout=3, capture_output=True, text=True)
    except (OSError, subprocess.TimeoutExpired) as error:
        print("BWRAP_PROBE: exception", type(error).__name__, str(error), flush=True)
        return False
    print("BWRAP_PROBE:", result.returncode, result.stderr.strip(), flush=True)
    return result.returncode == 0


def boundary(request):
    if not enabled():
        raise HTTPException(404)
    origin = request.headers.get("origin")
    expected = os.getenv("ASKSARN_UPLOAD_ORIGIN") or str(request.base_url).rstrip("/")
    if hosted() and not os.getenv("ASKSARN_UPLOAD_ORIGIN"):
        raise HTTPException(503, "Hosted origin is required")
    if request.method != "GET" and (origin != expected or request.headers.get("x-asksarn") != "beta"):
        raise HTTPException(403, "Invalid origin")
    if hosted() and not expected.startswith("https://"):
        raise HTTPException(503, "Hosted origin must use HTTPS")


def current(request):
    boundary(request)
    store = request.app.state.beta
    store.clean()
    token = request.cookies.get("asksarn_beta")
    session = store.sessions.get(token)
    if not session:
        raise HTTPException(401, "เซสชันหมดอายุ กรุณาเข้าสู่ระบบอีกครั้ง")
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


@router.get("")
async def screen(request: Request):
    boundary(request)
    return HTMLResponse((private.ROOT / "upload_beta.html").read_text(encoding="utf8"),
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                 "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY"})


@router.post("/session")
async def login(request: Request):
    boundary(request)
    store = request.app.state.beta
    store.clean()
    now = monotonic()
    store.login_hits = [t for t in store.login_hits if now-t < 60]
    if len(store.login_hits) >= 20:
        raise HTTPException(429, "กรุณาลองใหม่ภายหลัง")
    store.login_hits.append(now)
    if len(store.sessions) >= MAX_SESSIONS:
        raise HTTPException(429, "เซสชันเต็ม กรุณาลองใหม่ภายหลัง")
    token = secrets.token_urlsafe(32)
    store.sessions[token] = Session(now)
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
                         "download": f"/upload-beta/files/{key}/{doc.revision}",
                         "suggestions": discovery_result(doc, key, doc.discovery)["suggestions"] if doc.discovery else []},
            "expires_in": TTL}


@router.post("/document")
async def upload(request: Request):
    store, token, session = current(request)
    if session.doc is not None:
        raise HTTPException(409, "กรุณาลบเอกสารเดิมก่อน")
    name = unquote(request.headers.get("x-filename", "uploaded.pdf"))
    if (not name.lower().endswith(".pdf") or len(name) > 160 or not name.isprintable()
            or "/" in name or chr(92) in name):
        raise HTTPException(415, "ชื่อไฟล์ PDF ไม่ถูกต้อง")
    if request.headers.get("content-type") != "application/pdf":
        raise HTTPException(415, "รองรับ PDF เท่านั้น")
    if store.uploads >= 1 or store.reserved + sum(len(s.doc.data) for s in store.sessions.values() if s.doc) + private.LIMIT > MAX_BYTES:
        raise HTTPException(429, "พื้นที่อัปโหลดเต็ม")
    store.uploads += 1
    store.reserved += private.LIMIT
    try:
        data = await read_body(request, private.LIMIT)
        if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
            raise HTTPException(422, "รูปแบบ PDF ไม่สมบูรณ์")
        if not await run_in_threadpool(isolated):
            raise HTTPException(503, "Hosted parser isolation unavailable")
        doc = await run_in_threadpool(parse_worker, data, hosted(), name)
        store.clean()
        if store.sessions.get(token) is not session or session.doc is not None:
            raise HTTPException(401, "เซสชันหมดอายุ")
        session.doc = doc
        session.document_id = secrets.token_urlsafe(24)
        return {"id": session.document_id, "revision": doc.revision}
    finally:
        store.uploads -= 1
        store.reserved -= private.LIMIT


def parse_worker(data, network_isolated, filename="uploaded.pdf"):
    # Give the child a minimal environment. Hosted workers also require a
    # network namespace. Resource limits are enforced by pdf_worker.py.
    command = [sys.executable, "-B", str(private.ROOT / "pdf_worker.py")]
    if network_isolated:
        command = [*sandbox_command(), sys.executable, "-B", "/work/pdf_worker.py"]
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
    return {"deleted": True}


@router.get("/files/{key}/{revision}")
async def download(key: str, revision: str, request: Request):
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
        payload = json.loads(await read_body(request, 4096))
        question = payload["question"].strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(422, "กรุณาระบุคำถาม") from None
    if payload.get("revision", doc.revision) != doc.revision:
        raise HTTPException(404, "Document revision changed")
    if not 1 <= len(question) <= 300 or payload.get("cloud_consent") is not True:
        raise HTTPException(422, "กรุณาระบุคำถามและยินยอมส่งข้อมูลไป Google")
    store.clean()
    if store.sessions.get(token) is not session or session.doc is not doc:
        raise HTTPException(404, "Document or session expired")
    is_discovery = discovery.matches(question)
    if is_discovery and doc.discovery is not None:
        return discovery_result(doc, key, doc.discovery)
    if not public_gemini.ready():
        raise HTTPException(503, "Gemini ยังไม่พร้อม")
    if store.requests >= MAX_REQUESTS or session.calls >= 10:
        raise HTTPException(429, "ถึงขีดจำกัดคำขอ")
    store.requests += 1
    session.calls += 1
    try:
        try:
            limiter = request.app.state.public_limiter
            if is_discovery:
                proposal = await run_in_threadpool(discovery.get, doc, public=True, consent=True,
                                                   generation=limiter.generation(token),
                                                   include_pdf=payload.get("pdf_consent") is True)
                if proposal is None and payload.get("pdf_consent") is True:
                    # Keep the discovery response format when PDF input fails.
                    proposal = await run_in_threadpool(discovery.get, doc, public=True, consent=True,
                                                       generation=limiter.generation(token))
                if proposal is None:
                    # Some PDFs cannot yield the stricter discovery schema. Use
                    # the normal grounded answer path with an explicit request.
                    result = await run_in_threadpool(
                        gemini.ask, "จากเอกสารนี้ ช่วยสรุปหัวข้อสำคัญและยกตัวอย่างคำถามที่ตอบได้จากเอกสาร",
                        doc, consent=True, public=True, fallback_pages=True,
                        generation=limiter.generation(token))
            else:
                result = await run_in_threadpool(gemini.ask, question, doc, consent=True, public=True,
                                                 fallback_pages=True, generation=limiter.generation(token))
        except public_gemini.LimitError as error:
            raise HTTPException(429, "ถึงขีดจำกัด Gemini", headers={"Retry-After": str(error.retry_after)}) from None
        store.clean()
        if store.sessions.get(token) is not session or session.doc is not doc:
            raise HTTPException(404, "เอกสารถูกลบหรือเซสชันหมดอายุ")
        if is_discovery and proposal is not None:
            return discovery_result(doc, key, proposal)
        if result["status"] == "error":
            raise HTTPException(503, "Gemini ไม่พร้อมใช้งานชั่วคราว")
        if is_discovery and result["status"] != "answered":
            raise HTTPException(503, "Gemini ยังสร้างคำถามแนะนำที่ตรวจสอบหลักฐานได้ไม่สำเร็จ กรุณาลองอีกครั้ง")
        url = f"/upload-beta/files/{key}/{doc.revision}"
        return {"status": result["status"], "answer": result["answer"],
                "evidence": [{"page": e["page_number"], "quote": e["quote"],
                              "download": url} for e in result["evidence"]]}
    finally:
        store.requests -= 1


def discovery_result(doc, key, proposal):
    result = discovery.response(doc, key, proposal, prefix="/upload-beta/files")
    result["evidence"] = [dict(page=e["page"], quote=e["excerpt"], download=e["pdf"])
                          for e in result["evidence"]]
    return result
