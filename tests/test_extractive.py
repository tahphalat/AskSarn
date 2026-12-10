from fastapi.testclient import TestClient

import app
from extractive import extract
from ingest import Page
from retrieve import PageRecord


def ask(question, text):
    return extract(question,[PageRecord("greenhouse.pdf",Page(7,text))])


def test_new_topic_direct_and_reordered_preserve_original():
    text = "รอบชมสวนรองรับได้ ๑๒ คนต่อรอบ"
    for question in ("รอบชมสวนรองรับได้กี่คน", "ต่อรอบ รองรับได้กี่คนในรอบชมสวน"):
        result = ask(question,text)
        assert result.quote == text
        assert (result.source_filename,result.page_number) == ("greenhouse.pdf",7)


def test_missing_fact_wrong_unit_and_wrong_numeric_condition():
    question = "รอบชมสวนใช้เวลากี่นาที"
    for text in ("รอบชมสวนใช้เวลาตามสภาพอากาศ","รอบชมสวนใช้เวลา 2 ชั่วโมง"):
        assert ask(question,text).status == "no_evidence"
    assert ask("รอบชมสวนวันที่ 2 ใช้เวลากี่นาที",
               "รอบชมสวนวันที่ 12 ใช้เวลา 30 นาที").quote is None


def test_conditional_negation_is_not_detached():
    text = "หากฝนตก\r\nไม่อนุญาตให้เข้าชมสวน"
    assert ask("เข้าชมสวนได้ไหม",text).quote == text


def test_two_adjacent_facts_need_both_lines():
    a = "รอบชมสวนรองรับ 12 คน"
    b = "รอบชมสวนใช้เวลา 40 นาที"
    q = "รอบชมสวนรองรับกี่คนและรอบชมสวนใช้เวลากี่นาที"
    assert ask(q,a+"\n"+b).quote == a+"\n"+b
    assert ask(q,a).status == "no_evidence"


def test_private_opt_in_and_public_unchanged(monkeypatch):
    monkeypatch.setenv("ASKSARN_PRIVATE","1")
    monkeypatch.delenv("RENDER",raising=False)
    monkeypatch.delenv("ASKSARN_ANSWER",raising=False)
    with TestClient(app.app,base_url="http://127.0.0.1",client=("127.0.0.1",1234),
                    headers={"X-AskSarn":"local"}) as c:
        c.get("/private")
        key = c.post("/private/files",content=app.TRAINING_PDF.read_bytes(),
                     headers={"X-Filename":"sample.pdf","Content-Type":"application/pdf"}).json()["id"]
        path = "/private/files/"+key
        payload = {"question":"ยื่นคำขอเบิกค่าเดินทางไปอบรมภายในกี่วัน"}
        assert c.post(path,json=payload).json()["citation"] is None
        monkeypatch.setenv("ASKSARN_ANSWER","extractive")
        result = c.post(path,json=payload).json()
        assert "15 วัน" in result["answer"]["quote"]
        assert result["citation"].endswith("#page=2")
        assert c.get(result["citation"]).content == app.TRAINING_PDF.read_bytes()
        assert c.post("/ask",json=payload).json()["status"]=="no_evidence"
        c.delete(path)
        assert c.get(result["citation"]).status_code==404
