"""Local AskSarn demo with scoped search and a travel-only answer demo."""

import logging
import os
from time import perf_counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, StringConstraints

from answer import Answer, answer_question
from catalog import load, search


ROOT = Path(__file__).resolve().parent
DEMO_PDF = ROOT / "fixtures" / "travel-policy-chat.pdf"
TRAINING_PDF = ROOT / "fixtures" / "training.pdf"
PDF_URL = "/demo/travel-policy-chat.pdf"


@asynccontextmanager
async def lifespan(app: FastAPI):
    start = perf_counter()
    revision = os.getenv("RENDER_GIT_COMMIT", "local")
    docs = {}
    app.state.ready = False
    for key, path in (("travel", DEMO_PDF), ("training", TRAINING_PDF)):
        try:
            docs[key] = load(path)
        except Exception as exc:
            message = (f"stage=index status=failed document={key} revision={revision} "
                       f"count={len(docs)} elapsed_ms={(perf_counter()-start)*1000:.2f}")
            error = FileNotFoundError if isinstance(exc, FileNotFoundError) else RuntimeError
            raise error(f'{message} error={type(exc).__name__}') from None
    app.state.docs = docs
    app.state.records = docs["travel"].records
    app.state.ready = True
    logging.getLogger("uvicorn.error").info(
        "stage=index status=ready count=%d revision=%s elapsed_ms=%.2f",
        len(docs), revision, (perf_counter()-start)*1000,
    )
    try:
        yield
    finally:
        app.state.ready = False


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


class Question(BaseModel, extra='forbid'):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(ROOT / "index.html", media_type="text/html; charset=utf-8")


@app.get(PDF_URL, include_in_schema=False)
def demo_pdf(request: Request):
    return Response(request.app.state.docs["travel"].data, media_type="application/pdf")


@app.post("/ask")
def ask(payload: Question, request: Request) -> Answer:
    return answer_question(payload.question, request.app.state.records)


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
    return search(payload.question, selected)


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
