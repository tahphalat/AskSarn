"""Public demo development smoke. Offline by default. --live sends one sample question."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import gemini
from app import app
from catalog import search


# Each fixture supplies a semantic expectation separately from its verbatim quote.
CASES = [
    ("travel-direct", "travel", "ยื่นคำขอเบิกภายในกี่วัน", 2,
     "ยื่นคำขอเบิกภายใน 30 วัน นับจากวันสิ้นสุดการเดินทาง", "ภายใน 30 วัน นับจากวันสิ้นสุดการเดินทาง"),
    ("travel-paraphrase", "travel", "กลับจากทริปงานแล้วมีเวลากี่วันในการส่งเรื่องคืนเงิน", 2,
     "ยื่นคำขอเบิกภายใน 30 วัน นับจากวันสิ้นสุดการเดินทาง", "ภายใน 30 วัน นับจากวันสิ้นสุดการเดินทาง"),
    ("training-direct", "training", "ต้องแนบเอกสารอะไรพร้อมคำขอเบิกค่าเดินทางไปอบรม", 2,
     "แนบหนังสือรับรองการเข้าอบรมพร้อมคำขอเบิก", "แนบหนังสือรับรองการเข้าอบรม"),
    ("training-paraphrase", "training", "จะไปเรียนคอร์ส ต้องให้ใครไฟเขียวก่อน", 1,
     "พนักงานต้องขออนุมัติจากหัวหน้าทีมก่อนเดินทางไปอบรม", "ขออนุมัติจากหัวหน้าทีมก่อนเดินทางไปอบรม"),
    ("wrong-document", "travel", "ต้องแนบหนังสือรับรองการเข้าอบรมพร้อมคำขอเบิกหรือไม่", None, "", ""),
    ("compound", "training", "ยื่นเบิกค่าเดินทางไปอบรมภายในกี่วัน และค่าแท็กซี่เบิกได้สูงสุดกี่บาท", 2,
     "ยื่นคำขอเบิกค่าเดินทางไปอบรมภายใน 15 วัน นับจากวันจบการอบรม",
     "ภายใน 15 วัน นับจากวันจบการอบรม ส่วนเพดานค่าแท็กซี่ไม่พบหลักฐาน"),
    ("no-answer", "travel", "รหัสไวไฟอะไร", None, "", ""),
]
for case in json.loads((Path(__file__).resolve().parents[1] /
                       "evaluation/multidomain_mini_v1/eval_cases.json").read_text(encoding="utf8")):
    if case["category"] == "direct":
        CASES.append((case["id"], case["document_id"], case["question"], case["pages"][0],
                      case["evidence"][0]["quote"], case["expected_answer"]))

ALIASES = {
    "ส่งเรื่องคืนเงิน": "ยื่นคำขอเบิก",
    "ไฟเขียว": "อนุมัติ",
    "เรียนคอร์ส": "อบรม",
}


def mock_post(body, **kwargs):
    data = json.loads(body["contents"][0]["parts"][0]["text"])
    _, scope, _, _, quote, answer = next(case for case in CASES if case[2] == data["question"])
    permitted = {record.page.text[:4000] for record in app.state.docs[scope].records}
    assert all(item["text"] in permitted for item in data["candidates"])
    span = next((item for item in data["candidates"] if quote and quote in item["text"]), None)
    result = dict(status="no_evidence", answer="", evidence=[])
    if span:
        result = dict(status="answered", answer=answer,
                      evidence=[dict(candidate_id=span["candidate_id"], quote=quote)])
    envelope = dict(candidates=[dict(finishReason="STOP", content=dict(parts=[dict(text=json.dumps(result))]))])
    return 200, json.dumps(envelope).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    with ExitStack() as stack:
        if not args.live:
            stack.enter_context(patch.dict("os.environ", {
                "ASKSARN_PUBLIC_GEMINI": "1", "ASKSARN_ALLOW_CLOUD": "1",
                "GEMINI_API_KEY": "dev-mock-only", "GEMINI_MODEL": gemini.DEFAULT,
                "ASKSARN_PUBLIC_GEMINI_RPM": "20", "ASKSARN_PUBLIC_GEMINI_MAX_CALLS": "20",
            }))
            stack.enter_context(patch.object(gemini, "post", side_effect=mock_post))
        client = stack.enter_context(TestClient(app))
        if not client.get("/config").json()["public_gemini"]:
            parser.error("Set the public Gemini environment variables before using --live")
        for name, scope, question, expected, quote, answer in CASES[:1] if args.live else CASES:
            doc = app.state.docs[scope]
            old_pages = [hit["page"] for hit in search(question, {scope: doc})["results"]]
            new_pages = [hit.page_number for hit in gemini.candidates(question, doc.records)]
            expanded = " ".join([question, *(term for phrase, term in ALIASES.items() if phrase in question)])
            expanded_pages = [hit.page_number for hit in gemini.candidates(expanded, doc.records)]
            legacy = client.post("/ask", json={"question": question}).json()["status"] if scope == "travel" else (
                "related_excerpt" if old_pages else "no_evidence"
            )
            response = client.post("/ask", json={"question": question, "scope": scope})
            data = response.json()
            status = data.get("status", f"HTTP {response.status_code}")
            if not expected:
                verdict = "abstained" if status == "no_evidence" else "answer_failure"
            elif expected not in new_pages:
                verdict = "retrieval_miss"
            elif args.live:
                verdict = "manual_semantic_review" if status == "answered" else "answer_failure"
            else:
                verdict = "fixture_match" if status == "answered" and data["answer"] == answer else "answer_failure"
            row = dict(case=name, old_pages=old_pages, original=new_pages, expanded=expanded_pages,
                       legacy=legacy, gemini=status, verdict=verdict)
            if args.live and status == "answered":
                row.update(answer=data["answer"], evidence=data["evidence"], expected_quote=quote)
            print(json.dumps(row, ensure_ascii=False))
            if (args.live and verdict != "manual_semantic_review") or verdict == "answer_failure":
                return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
