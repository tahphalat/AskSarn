from shutil import copyfile

from app import DEMO_PDF
from scripts.check_demo import check_demo


def test_missing_document_startup_and_recovery(tmp_path):
    temporary_pdf = tmp_path / DEMO_PDF.name

    broken = check_demo(temporary_pdf, repetitions=1)
    assert broken["failures"] == [
        {"stage": "ingestion", "check": "startup", "detail": "FileNotFoundError"}
    ]
    assert broken["startup_ms"] is None
    assert broken["warm_post"] == {"samples": 0, "p50_ms": None, "p95_ms": None}

    copyfile(DEMO_PDF, temporary_pdf)
    recovered = check_demo(temporary_pdf, repetitions=1)
    assert recovered["failures"] == []
    assert recovered["checks"] == {
        "source_pdf": True, "deadline": True, "pets": True, "blank": True,
        "japanese-cookbook": True, "coffee-machine-manual": True, "annual-financial-report": True,
    }
    assert recovered["counts"] == {"answered": 1, "abstained": 1, "rejected": 1, "errors": 0}
    assert recovered["warm_post"]["samples"] == 3


def test_request_failure_is_distinct_from_ingestion_failure(monkeypatch):
    def fail(*args):
        raise RuntimeError("This exception message should not enter the report")

    monkeypatch.setattr("app.answer_question", fail)
    report = check_demo(repetitions=1)

    assert report["startup_ms"] is not None
    assert report["counts"] == {"answered": 0, "abstained": 0, "rejected": 1, "errors": 2}
    assert report["failures"] == [
        {"stage": "request", "check": check, "detail": "HTTP 500 or response mismatch"}
        for check in ("deadline", "pets")
    ]
