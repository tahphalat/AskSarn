"""Local AskSarn demo over a single bundled PDF."""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, StringConstraints

from answer import Answer, answer_question
from retrieve import read_pdf_records


ROOT = Path(__file__).resolve().parent
DEMO_PDF = ROOT / "fixtures" / "travel-policy-chat.pdf"
PDF_URL = "/demo/travel-policy-chat.pdf"


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.records = read_pdf_records(DEMO_PDF)
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


class Question(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(ROOT / "index.html", media_type="text/html; charset=utf-8")


@app.get(PDF_URL, include_in_schema=False)
def demo_pdf():
    return FileResponse(DEMO_PDF, media_type="application/pdf")


@app.post("/ask")
def ask(payload: Question, request: Request) -> Answer:
    return answer_question(payload.question, request.app.state.records)
