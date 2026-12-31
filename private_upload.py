"""Loopback-only, single-process private library. Nothing is written to disk."""
import asyncio
import gemini
import discovery
import json
import os
import secrets
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from answer import answer_question
from extractive import extract
from catalog import Document, index, search
from ingest import Page

LIMIT = 5 * 1024 * 1024
TTL = 1800
TIMEOUT = 15
ROOT = Path(__file__).parent
router = APIRouter(prefix="/private")


def enabled(request):
    return (os.getenv("ASKSARN_PRIVATE") == "1" and not os.getenv("RENDER")
            and request.client is not None and request.client.host in ("127.0.0.1", "::1")
            and request.url.hostname in ("127.0.0.1", "localhost", "::1"))


@dataclass
class Session:
    last: float
    docs: dict[str, Document] = field(default_factory=dict)


class Store:
    def __init__(self):
        self.sessions = {}
        self.worker = asyncio.Lock()

    def clean(self):
        for key, session in list(self.sessions.items()):
            if monotonic() - session.last >= TTL:
                session.docs.clear()
                del self.sessions[key]

    async def sweep(self):
        while True:
            await asyncio.sleep(300)
            self.clean()


def session(request, response=None):
    store = request.app.state.private
    store.clean()
    key = request.cookies.get("asksarn")
    if key not in store.sessions:
        if response is None:
            raise HTTPException(404, "ไม่พบเอกสารหรือเซสชันหมดอายุ กรุณาโหลดใหม่")
        key = secrets.token_urlsafe(32)
        store.sessions[key] = Session(monotonic())
        response.set_cookie("asksarn", key, httponly=True, samesite="strict", path="/private")
    current = store.sessions[key]
    current.last = monotonic()
    return current


def owned(request, key):
    doc = session(request).docs.get(key)
    if doc is None:
        raise HTTPException(404, "ไม่พบเอกสารในเซสชันนี้")
    return doc


def parse(name, data):
    try:
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "pdf_worker.py")], input=data,
            env={k:v for k,v in os.environ.items() if k != "GEMINI_API_KEY"},
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=TIMEOUT, check=True,
        )
        output = json.loads(result.stdout)
        if "error" in output:
            raise HTTPException(422, output["error"])
        pages = [Page(i, text) for i, text in enumerate(output["pages"], 1)]
        return index(name, data, pages)
    except subprocess.TimeoutExpired:
        raise HTTPException(408, "อ่านเกิน 15 วินาที กรุณาแบ่งไฟล์") from None
    except (ValueError, OSError, subprocess.CalledProcessError):
        raise HTTPException(422, "อ่านไม่ได้หรือทรัพยากรไม่พอ ลองส่งออก PDF ที่เลือกคัดลอกข้อความได้") from None


@router.get("")
async def screen(request: Request):
    html = (ROOT / "index.html").read_text(encoding="utf8").split("<main>")[0]
    mode = ("ทดลองเลือกข้อความ · ตรวจเงื่อนไขและตัวเลขกับ PDF ทุกครั้ง"
            if gemini.strategy() == "extractive" else "กฎเดิมสำหรับการเดินทาง")
    cloud = gemini.strategy() == "gemini"
    if cloud:
        mode = ("Gemini · ส่งคำถามและข้อความต้นฉบับสูงสุด 3 หน้าไปยัง Google เมื่อยินยอมแต่ละครั้ง "
                "อาจครอบคลุมทั้งเอกสารสั้น ใช้เฉพาะข้อมูลสังเคราะห์ การลบในเครื่องไม่ลบข้อมูลที่ส่งแล้ว")
        if gemini.configuration_error():
            mode = "Gemini ยังไม่พร้อม · ตรวจการตั้งค่า · " + mode
    body = (ROOT / "private.html").read_text(encoding="utf8")
    response = HTMLResponse(html + body.replace("{{mode}}", mode).replace("{{cloud}}", str(cloud).lower()))
    session(request, response)
    return response


@router.get("/files")
async def files(request: Request):
    return [dict(id=k, name=d.filename, size=len(d.data), pages=d.page_count,
                 warnings=d.warnings, preview=d.records[0].page.text[:600],
                 page=d.records[0].page.page_number, pdf=f"/private/files/{k}/{d.revision}")
            for k, d in session(request).docs.items()]


@router.post("/files")
async def upload(request: Request):
    current = session(request)
    if len(current.docs) >= 3:
        raise HTTPException(409, "จำกัด 3 ไฟล์ กรุณาลบบางไฟล์ก่อน")
    name = unquote(request.headers.get("x-filename", ""))
    if (not name.lower().endswith(".pdf") or len(name) > 160 or not name.isprintable()
            or "/" in name or chr(92) in name or request.headers.get("content-type") != "application/pdf"):
        raise HTTPException(415, "เลือกไฟล์ PDF ชื่อไม่เกิน 160 ตัวอักษร")
    lock = request.app.state.private.worker
    if lock.locked():
        raise HTTPException(429, "กำลังอ่านไฟล์อื่น กรุณาลองอีกครั้ง")
    async with lock:
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > LIMIT:
                raise HTTPException(413, "จำกัดไฟล์ละ 5 MiB")
            data.extend(chunk)
        if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
            raise HTTPException(422, "รูปแบบ PDF ไม่สมบูรณ์")
        doc = await run_in_threadpool(parse, name, bytes(data))
        if session(request) is not current:
            raise HTTPException(404)
        key = secrets.token_urlsafe(18)
        current.docs[key] = doc
        return {"id": key}


@router.delete("/files/{key}")
async def delete(key: str, request: Request):
    owned(request, key)
    del session(request).docs[key]
    return {"deleted": True}


@router.get("/files/{key}/{revision}")
async def pdf(key: str, revision: str, request: Request):
    doc = owned(request, key)
    if doc.revision != revision:
        raise HTTPException(404)
    return Response(doc.data, media_type="application/pdf")


@router.post("/files/{key}")
async def ask(key: str, request: Request):
    owned(request, key)
    try:
        payload = await request.json()
        question = payload["question"].strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(422, "กรุณาระบุคำถาม") from None
    if not 1 <= len(question) <= 300:
        raise HTTPException(422, "ระบุคำถาม 1–300 ตัวอักษร")
    doc = owned(request, key)
    if discovery.matches(question):
        consent = payload.get("cloud_consent")
        proposal = await run_in_threadpool(discovery.get, doc, public=False, consent=consent,
                                           english=discovery.english_help(question))
        if owned(request, key) is not doc:
            raise HTTPException(404)
        result = discovery.response(doc, key, proposal, prefix="/private/files")
        cloud = dict(status=result["status"], answer=result["answer"],
                     evidence=[dict(page_number=e["page"], quote=e["excerpt"],
                                    source_filename=doc.filename, citation=e["citation"])
                               for e in result["evidence"]])
        if consent is not True:
            cloud.update(status="error", diagnostics={"error": "consent_required"})
        return dict(answer={"status": cloud["status"]}, citation=None, cloud=cloud,
                    related={"results": []}, mode="discovery")
    if gemini.strategy() == "gemini":
        result = await run_in_threadpool(gemini.ask, question, doc,
                                         consent=payload.get("cloud_consent"))
        if owned(request, key) is not doc:
            raise HTTPException(404)
        url = f"/private/files/{key}/{doc.revision}"
        for item in result["evidence"]:
            item["citation"] = f"{url}#page={item['page_number']}"
        first = next(iter(result["evidence"]), {})
        legacy = dict(status=result["status"], quote=first.get("quote"),
                      source_filename=first.get("source_filename"), page_number=first.get("page_number"))
        return dict(answer=legacy, citation=first.get("citation"), cloud=result,
                    related=search(question, {key:doc}, prefix="/private/files", min_score=0))
    experimental = gemini.strategy() == "extractive"
    select = extract if experimental else answer_question
    answer = select(question, doc.records)
    url = f"/private/files/{key}/{doc.revision}"
    return dict(answer=answer, citation=f"{url}#page={answer.page_number}" if answer.quote else None,
                related=search(question, {key: doc}, prefix="/private/files",
                               min_score=0 if experimental else 0.25))
