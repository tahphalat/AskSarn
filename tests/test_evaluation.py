from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app
from evaluation.run import predict_one, questions, unique, save, read
from evaluation.score import evaluate, summary, norm, latency, report

Q = dict(id="q", question="กลับจากเดินทางแล้วต้องยื่นเบิกภายในกี่วัน", document="x.pdf")
G = dict(**Q, type="multi_fact", answerable=True, expected_answer="สองเงื่อนไข",
         pages=[1,2], evidence=[dict(page=1,quote="๓ วันทำงาน"),dict(page=2,quote="ไม่อนุญาต")])
D = dict(pages={"1":"3 วันทำงาน","2":"ไม่อนุญาต"},pdf="/doc",total=2,ms=1)
R = dict(**Q, ranked=[dict(source_filename="x.pdf",page_number=int(p),text=t)
                      for p,t in D["pages"].items()],answer=dict(status="no_evidence"))


def test_input_contract(tmp_path):
    with pytest.raises(ValueError):
        unique([Q,Q])
    save(tmp_path/"questions.json",[G])
    with pytest.raises(ValueError):
        questions(tmp_path)
    save(tmp_path/"questions.json",[Q])
    assert questions(tmp_path)==[Q]


def test_normalization_keeps_conditions():
    assert norm("๓  วันทำงาน")==norm("3\nวันทำงาน")
    assert norm("3 วัน")!=norm("3 วันทำงาน")
    assert norm("ไม่อนุญาต")!=norm("อนุญาต")


def test_multiple_spans_and_errors():
    row=evaluate(G,R,D)
    assert row["hits1"]==1 and row["hits3"]==2
    assert evaluate(G,dict(R,ranked=[dict(R["ranked"][0],text="คนละเรื่อง")]),D)["hits1"]==0
    negative=dict(G,answerable=False,evidence=[],pages=[],type="unanswerable")
    rows=[row,evaluate(negative,R,D),evaluate(negative,dict(R,error="timeout"),D)]
    m=summary(rows)
    assert m["correct"]=="1/3" and m["errors"]==1
    assert m["abstention_precision"]=="1/2" and m["abstention_recall"]=="1/2"
    assert m["complete1"]=="0/1" and m["complete3"]=="1/1"
    assert latency([1,2,5,None])==dict(n=3,p50=2,p95=5)


def test_review_import_without_prediction(tmp_path):
    answer=dict(status="answered",source_filename="x.pdf",page_number=1,quote="3 วันทำงาน")
    r=dict(R,answer=answer,citation="/doc#page=1")
    assert evaluate(G,r,D)["result"]=="pending"
    assert evaluate(G,dict(r,citation="/wrong"),D)["result"]=="incorrect"
    run=dict(meta={"commit":"test"},documents={"x.pdf":D},predictions=[r],diagnostic=[])
    report(tmp_path,run,{"q":G},"hash")
    (tmp_path/"review.csv").write_text("id,decision\nq,incorrect\n")
    report(tmp_path,run,{"q":G},"hash")
    assert read(tmp_path/"metrics.json")["overall"]["pending"]==0
    with pytest.raises(ValueError):
        evaluate(G,dict(R,error="failure"),D,"correct")


def test_observation_preserves_real_response(monkeypatch):
    monkeypatch.setenv("ASKSARN_PRIVATE","1")
    monkeypatch.delenv("RENDER",raising=False)
    with TestClient(app.app,base_url="http://127.0.0.1",client=("127.0.0.1",1234),
                    headers={"X-AskSarn":"local"}) as c:
        c.get("/private")
        key=c.post("/private/files",content=app.DEMO_PDF.read_bytes(),
                   headers={"Content-Type":"application/pdf","X-Filename":"x.pdf"}).json()["id"]
        path="/private/files/"+key
        for text in (Q["question"],"พาสัตว์เลี้ยงไปด้วยได้ไหม"):
            plain=c.post(path,json={"question":text}).json()
            observed=predict_one(c,path,dict(Q,question=text))
            assert observed["answer"]==plain["answer"]
            assert observed["citation"]==plain["citation"]
            assert [h["page_number"] for h in observed["ranked"][:3]]==[
                h["page"] for h in plain["related"]["results"]]
        c.delete(path)


def test_always_abstain_and_unavailable_precision():
    negative = dict(G, answerable=False, evidence=[], pages=[], type="unanswerable")
    rows = [evaluate(G, R, D), evaluate(negative, dict(R, error="timeout"), D)]
    metrics = summary(rows)
    assert metrics["always_abstain"] == "1/2"
    assert metrics["correct"] == "0/2"
    assert metrics["citation_provenance"] == "N/A (0/0)"


def test_rank_cutoff_and_two_facts_on_one_page():
    gold = dict(G, pages=[1], evidence=[dict(page=1, quote=t) for t in ("first", "second")])
    hits = [dict(source_filename="x.pdf", page_number=2, text="other"),
            dict(source_filename="x.pdf", page_number=1, text="first")]
    row = evaluate(gold, dict(R, ranked=hits), D)
    assert row["hits1"] == 0 and row["hits3"] == 1
    assert row["all_pages3"] and summary([row])["complete3"] == "0/1"
