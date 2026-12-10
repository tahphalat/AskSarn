from fastapi.testclient import TestClient

from app import app


DEADLINE = "กลับจากเดินทางแล้วต้องยื่นเบิกภายในกี่วัน"
PETS = "พาสัตว์เลี้ยงไปด้วยได้ไหม"


def test_ask_deadline_returns_exact_cited_quote():
    with TestClient(app) as client:
        response = client.post("/ask", json={"question": DEADLINE})

    assert response.status_code == 200
    assert response.json() == {
        "status": "answered",
        "quote": "ยื่นคำขอเบิกภายใน 30 วัน นับจากวันสิ้นสุดการเดินทาง",
        "source_filename": "travel-policy-chat.pdf",
        "page_number": 2,
    }


def test_ask_pets_abstains_without_citation():
    with TestClient(app) as client:
        response = client.post("/ask", json={"question": PETS})

    assert response.status_code == 200
    assert response.json() == {
        "status": "no_evidence",
        "quote": None,
        "source_filename": None,
        "page_number": None,
    }


def test_ask_rejects_blank_input():
    with TestClient(app) as client:
        response = client.post("/ask", json={"question": "   "})

    assert response.status_code == 422
