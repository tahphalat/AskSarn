"""Local AskSarn demo with scoped search and a travel-only answer demo."""

import asyncio
import json
import logging
import os
from time import perf_counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, StringConstraints, ValidationError
from starlette.concurrency import run_in_threadpool

import discovery
import private_upload as private
import public_gemini
import upload_beta
from answer import answer_question
from catalog import load, search


ROOT = Path(__file__).resolve().parent
DEMO_PDF = ROOT / "fixtures" / "travel-policy-chat.pdf"
TRAINING_PDF = ROOT / "fixtures" / "training.pdf"
PDF_URL = "/demo/travel-policy-chat.pdf"
DISCOVERY_CACHE = ROOT / "discovery_cache.json"


def document_registry():
    """Ordered public metadata and paths, shared by ingestion and the API."""
    return {
        "japanese-cookbook": {
            "primary": True,
            "path": ROOT / "new_documents" / "japanese-cookbook.pdf",
            "name": "ตำราอาหารญี่ปุ่น",
            "description": "สูตรอาหารและวิธีเตรียมวัตถุดิบ",
            "suggestions": ["ข้าวแกงกะหรี่ญี่ปุ่น Japanese Curry Rice แกงกะหรี่ข้นรสอ่อน เหมาะกับข้าวญี่ปุ่นร้อน",
                            "ราเม็งโชยุ Shoyu Ramen ราเม็งน้ำใสกลิ่นโชยุ ใช้โครงรสจากน้ำซุปไก่และเห็ดหอม"],
        },
        "coffee-machine-manual": {
            "primary": True,
            "path": ROOT / "new_documents" / "coffee-machine-manual.pdf",
            "name": "คู่มือเครื่องชงกาแฟ",
            "description": "การใช้งานและการบำรุงรักษาเครื่องชงกาแฟ",
            "suggestions": ["ข้อมูลจำเพาะและส่วนประกอบ เครื่องชงเอสเปรสโซ MVE-241 ไฟฟ้าและกำลังไฟ แรงดันชงที่ตั้งจากโรงงาน",
                            "เริ่มใช้งานครั้งแรก เตรียมภาชนะรองน้ำ ล้างถังน้ำกับถาดรองก่อนเสียบปลั๊ก"],
        },
        "annual-financial-report": {
            "primary": True,
            "path": ROOT / "new_documents" / "annual-financial-report.pdf",
            "name": "รายงานการเงินประจำปี",
            "description": "ผลประกอบการและข้อมูลทางการเงิน",
            "suggestions": ["บริษัท ธารวัตต์ โซลูชันส์ จำกัด รายงานการเงินประจำปี 2568 พร้อมข้อมูลเปรียบเทียบปี 2567 รายได้ กำไรสุทธิ", "โครงสร้างรายได้ รายได้จากการขายสินค้าและบริการทั้งหมดจำแนกได้ทั้งตามส่วนงานและที่ตั้งของลูกค้า"],
        },
        "travel": {
            "path": DEMO_PDF,
            "name": "นโยบายการเดินทาง",
            "description": "การอนุมัติก่อนเดินทางและกำหนดเบิกค่าเดินทางเพื่อปฏิบัติงาน",
            "suggestions": ["ต้องขออนุมัติก่อนเดินทางหรือไม่", "ต้องยื่นเบิกภายในกี่วัน",
                            "ยื่นคำขอเบิกนับจากวันไหน"],
        },
        "training": {
            "path": TRAINING_PDF,
            "name": "นโยบายการอบรม",
            "description": "การอนุมัติ กำหนดเบิก และเอกสารประกอบการเดินทางไปอบรม",
            "suggestions": ["ต้องขออนุมัติก่อนเดินทางไปอบรมหรือไม่", "ต้องยื่นเบิกค่าอบรมภายในกี่วัน",
                            "ต้องแนบหนังสือรับรองการเข้าอบรมหรือไม่"],
        },
    }


def load_discovery_cache():
    try:
        cache = json.loads(DISCOVERY_CACHE.read_text(encoding="utf8"))
        return cache if isinstance(cache, dict) else {}
    except (OSError, ValueError):
        return {}


def verified_discovery(scope, metadata, doc, cache):
    """Expose only cached, revision-bound questions with original page evidence."""
    entry = cache.get(scope)
    if not isinstance(entry, dict) or entry.get("revision") != doc.revision:
        return []
    items = entry.get("items")
    if not isinstance(items, list):
        return []
    pages = {record.page.page_number: record.page.text for record in doc.records}
    suggestions = []
    for item in items:
        if not isinstance(item, dict):
            continue
        question, page, quote = item.get("question"), item.get("page"), item.get("quote")
        if (not isinstance(question, str) or not question.strip() or len(question) > 300
                or type(page) is not int or not isinstance(quote, str) or not quote.strip()
                or quote not in pages.get(page, "")):
            continue
        if any(suggestion["question"] == question for suggestion in suggestions):
            continue
        url = f"/documents/{scope}/{doc.revision}#page={page}"
        suggestions.append(dict(question=question, page=page, quote=quote,
                                document_id=scope, revision=doc.revision, url=url))
        if len(suggestions) == 5:
            break
    return suggestions


def discovery_answer(question, scope, request):
    if scope not in request.app.state.docs or not discovery.matches(question):
        return None
    doc = request.app.state.docs[scope]
    english = discovery.english_help(question)
    legacy = [] if english else request.app.state.discovery[scope]
    proposal = discovery.cached(doc, english)
    if (not legacy or discovery.wants_overview(question)) and public_gemini.ready():
        try:
            proposal = discovery.get(doc, public=True, consent=True, english=english,
                                     generation=request.app.state.public_limiter.generation(
                                         public_gemini.client_key(request)))
        except public_gemini.LimitError as error:
            raise HTTPException(429, "โหมด AI ถึงขีดจำกัดชั่วคราว กรุณาลองใหม่ภายหลัง",
                                headers={"Retry-After": str(error.retry_after)}) from None
    return discovery.response(doc, scope, proposal, legacy=legacy)


@asynccontextmanager
async def lifespan(app: FastAPI):
    start = perf_counter()
    revision = os.getenv("RENDER_GIT_COMMIT", "local")
    docs = {}
    app.state.ready = False
    app.state.registry = document_registry()
    for key, metadata in app.state.registry.items():
        path = metadata["path"]
        try:
            docs[key] = load(path)
        except Exception as exc:
            message = (f"stage=index status=failed document={key} revision={revision} "
                       f"count={len(docs)} elapsed_ms={(perf_counter()-start)*1000:.2f}")
            error = FileNotFoundError if isinstance(exc, FileNotFoundError) else RuntimeError
            raise error(f'{message} error={type(exc).__name__}') from None
    app.state.docs = docs
    cache = load_discovery_cache()
    app.state.discovery = {key: verified_discovery(key, app.state.registry[key], doc, cache)
                           for key, doc in docs.items()}
    app.state.records = docs["travel"].records
    app.state.beta = upload_beta.BetaStore()
    beta_sweep = asyncio.create_task(app.state.beta.sweep())
    app.state.private = private.Store()
    app.state.public_limiter = public_gemini.PublicLimiter()
    sweep = asyncio.create_task(app.state.private.sweep())
    app.state.ready = True
    logging.getLogger("uvicorn.error").info(
        "stage=index status=ready count=%d revision=%s elapsed_ms=%.2f",
        len(docs), revision, (perf_counter()-start)*1000,
    )
    try:
        yield
    finally:
        beta_sweep.cancel()
        await asyncio.gather(beta_sweep, return_exceptions=True)
        app.state.beta.sessions.clear()
        sweep.cancel()
        await asyncio.gather(sweep, return_exceptions=True)
        app.state.private.sessions.clear()
        app.state.ready = False


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


app.include_router(private.router)
app.include_router(upload_beta.router)


@app.middleware("http")
async def beta_boundary(request, call_next):
    if not request.url.path.startswith("/upload-beta"):
        return await call_next(request)
    store = request.app.state.beta
    if store.inflight >= 12:
        return Response(status_code=429)
    store.inflight += 1
    try:
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response
    finally:
        store.inflight -= 1


@app.middleware("http")
async def private_boundary(request, call_next):
    if request.scope["path"].split("/", 2)[1] != "private":
        return await call_next(request)
    if not private.enabled(request):
        return Response(status_code=404)
    origin = request.headers.get("origin")
    if (origin and origin != str(request.base_url).rstrip("/")) or (
        request.method != "GET" and request.headers.get("x-asksarn") != "local"
    ):
        return Response(status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


class Question(BaseModel, extra='forbid'):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class AskRequest(Question):
    scope: str | None = None


@app.get("/", include_in_schema=False)
def home(request: Request):
    if private.enabled(request):
        html = (ROOT / "index.html").read_text(encoding="utf8")
        return Response(html.replace("</header>", '<p><a href="/private">เปิดพื้นที่ PDF ส่วนตัวในเครื่อง</a></p></header>'),
                        media_type="text/html", headers={"Cache-Control": "no-store"})
    headers = {}
    if upload_beta.enabled() and upload_beta.hosted():
        headers = {"X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                   "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    return FileResponse(ROOT / "index.html", media_type="text/html; charset=utf-8", headers=headers)


@app.get(PDF_URL, include_in_schema=False)
def demo_pdf(request: Request):
    return Response(request.app.state.docs["travel"].data, media_type="application/pdf")


@app.post("/ask")
async def ask(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 4096:
            raise HTTPException(413, "คำขอมีขนาดใหญ่เกินไป")
        body.extend(chunk)
    try:
        payload = AskRequest.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "กรุณาระบุเอกสารตัวอย่างและคำถามไม่เกิน 300 ตัวอักษร") from None
    return await run_in_threadpool(answer_sample, payload, request)


def answer_sample(payload: AskRequest, request: Request):
    scope = payload.scope
    docs = request.app.state.docs
    if scope is not None and scope not in docs:
        raise HTTPException(422, "Choose one document ID")
    discovery = discovery_answer(payload.question, scope, request)
    if discovery is not None:
        return discovery
    if scope is not None and public_gemini.public_enabled():
        if not public_gemini.ready():
            raise HTTPException(503, "โหมด AI ไม่พร้อมให้บริการชั่วคราว กรุณาลองใหม่")
        doc = docs[scope]
        try:
            return public_gemini.answer(
                payload.question, doc, scope, request.app.state.public_limiter,
                public_gemini.client_key(request),
            )
        except public_gemini.LimitError as error:
            raise HTTPException(
                429, "โหมด AI ถึงขีดจำกัดชั่วคราว กรุณาลองใหม่ภายหลัง",
                headers={"Retry-After": str(error.retry_after)},
            ) from None
        except public_gemini.ProviderError:
            raise HTTPException(503, "โหมด AI ไม่พร้อมให้บริการชั่วคราว กรุณาลองใหม่") from None
    if scope == "training":
        raise HTTPException(422, "โหมดกฎเดิมรองรับเฉพาะเอกสารการเดินทาง")
    if scope is not None and scope != "travel":
        return search(payload.question, {scope: docs[scope]})
    return answer_question(payload.question, request.app.state.records)


@app.get("/config", include_in_schema=False)
def config(response: Response):
    response.headers["Cache-Control"] = "no-store"
    result = {"public_gemini": public_gemini.ready()}
    invite = upload_beta.invite_required()
    if upload_beta.enabled() and invite is not None:
        result["upload_beta"] = True
        result["browser_pdf"] = upload_beta.hosted()
        result["upload_require_invite"] = invite
    return result


class SearchRequest(Question):
    scope: str


@app.post("/search")
def find(payload: SearchRequest, request: Request):
    docs = request.app.state.docs
    if payload.scope == "all":
        selected = docs
    elif payload.scope in docs:
        selected = {payload.scope: docs[payload.scope]}
    else:
        raise HTTPException(422, "Choose one document ID or explicitly select all")
    discovery = discovery_answer(payload.question, payload.scope, request)
    if discovery is not None:
        return discovery
    return search(payload.question, selected)


@app.get("/documents", include_in_schema=False)
def documents(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return [
        {"id": key, "filename": doc.filename,
         **{k: v for k, v in request.app.state.registry[key].items() if k != "path"},
         "url": f"/documents/{key}/{doc.revision}",
         "page_count": doc.page_count,
         "pages": doc.page_count,
         "discovery": discovery.response(doc, key, discovery.cached(doc),
                                         legacy=request.app.state.discovery[key])["suggestions"]}
        for key, doc in request.app.state.docs.items()
    ]


@app.get("/documents/{key}/{revision}")
def document(key: str, revision: str, request: Request):
    doc = request.app.state.docs.get(key)
    if doc is None or revision != doc.revision:
        raise HTTPException(404)
    return Response(doc.data, media_type="application/pdf")


@app.get("/health")
def health(request: Request):
    if not getattr(request.app.state, "ready", False):
        raise HTTPException(503, "Not ready")
    return {"status": "ready", "revision": os.getenv("RENDER_GIT_COMMIT", "local")}
