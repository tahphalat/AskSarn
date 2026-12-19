"""Offline smoke report for the bundled FastAPI demo."""

import argparse
from contextlib import ExitStack
from io import BytesIO
import json
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient
from pypdf import PdfReader

from app import DEMO_PDF, PDF_URL, app


DEADLINE = "กลับจากเดินทางแล้วต้องยื่นเบิกภายในกี่วัน"
PETS = "พาสัตว์เลี้ยงไปด้วยได้ไหม"
QUOTE = "ยื่นคำขอเบิกภายใน 30 วัน นับจากวันสิ้นสุดการเดินทาง"


def check_demo(document: Path = DEMO_PDF, repetitions: int = 10) -> dict:
    counts = {"answered": 0, "abstained": 0, "rejected": 0, "errors": 0}
    report = {"startup_ms": None, "counts": counts, "checks": {}, "failures": []}
    times = []

    def failed(stage, check, detail):
        counts["errors"] += 1
        report["failures"].append({"stage": stage, "check": check, "detail": detail})

    with patch("app.DEMO_PDF", document), ExitStack() as stack:
        started = perf_counter()
        try:
            client = stack.enter_context(TestClient(app, raise_server_exceptions=False))
        except Exception as error:
            failed("ingestion", "startup", type(error).__name__)
        else:
            report["startup_ms"] = round((perf_counter() - started) * 1000, 2)
            expected = {
                "deadline": (DEADLINE, 200, {
                    "status": "answered", "quote": QUOTE,
                    "source_filename": document.name, "page_number": 2,
                }, "answered"),
                "pets": (PETS, 200, {
                    "status": "no_evidence", "quote": None,
                    "source_filename": None, "page_number": None,
                }, "abstained"),
                "blank": ("   ", 422, None, "rejected"),
            }
            try:
                response = client.get(PDF_URL)
                pdf_ok = (
                    response.status_code == 200
                    and response.headers.get("content-type", "").split(";")[0] == "application/pdf"
                    and response.content == document.read_bytes()
                    and QUOTE in PdfReader(BytesIO(response.content)).pages[1].extract_text()
                )
                if not pdf_ok:
                    failed("request", "source_pdf", f"HTTP {response.status_code} or PDF mismatch")
            except Exception as error:
                pdf_ok = False
                failed("request", "source_pdf", type(error).__name__)
            report["checks"]["source_pdf"] = pdf_ok
            report["checks"].update(dict.fromkeys(expected, True))
            for doc in client.get("/documents").json()[:3]:
                scope = doc["id"]
                try:
                    result = client.post("/search", json={"scope": scope, "question": doc["suggestions"][0]})
                    hits = result.json()["results"]
                    assert hits and all(hit["document_id"] == scope for hit in hits)
                    for hit in hits:
                        assert hit["pdf"] == doc["url"]
                        assert hit["url"] == f"{doc['url']}#page={hit['page']}"
                        assert client.get(hit["pdf"]).content.startswith(b"%PDF")
                    report["checks"][scope] = True
                except Exception as error:
                    report["checks"][scope] = False
                    failed("request", scope, type(error).__name__)

            for _ in range(repetitions):
                for name, (question, status, body, outcome) in expected.items():
                    started = perf_counter()
                    try:
                        response = client.post("/ask", json={"question": question})
                        if response.status_code == status and (body is None or response.json() == body):
                            counts[outcome] += 1
                        else:
                            report["checks"][name] = False
                            failed("request", name, f"HTTP {response.status_code} or response mismatch")
                    except Exception as error:
                        report["checks"][name] = False
                        failed("request", name, type(error).__name__)
                    finally:
                        times.append((perf_counter() - started) * 1000)

    times.sort()
    report["warm_post"] = {
        "samples": len(times),
        "p50_ms": round(median(times), 2) if times else None,
        "p95_ms": round(times[ceil(0.95 * len(times)) - 1], 2) if times else None,
    }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--document", type=Path, default=DEMO_PDF, help="Local smoke fixture override")
    parser.add_argument("--repetitions", type=int, default=10)
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    report = check_demo(args.document, args.repetitions)
    print(json.dumps(report, indent=2))
    return int(bool(report["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())
