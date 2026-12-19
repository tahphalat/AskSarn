"""Run against a started release using synthetic requests only."""
import json
import sys
import time
from urllib.error import HTTPError
from urllib.request import urlopen


def get(path, **body):
    data = json.dumps(body).encode() if body else None
    from urllib.request import Request
    request = Request(sys.argv[1] + path, data, {"Content-Type": "application/json"})
    with urlopen(request, timeout=10) as response:
        return response.read()


if __name__ == "__main__":
    start = time.monotonic()
    for attempt in range(60):
        try:
            health = json.loads(get("/health"))
            break
        except OSError:
            if attempt == 59:
                raise
            time.sleep(1)
    assert health["status"] == "ready"
    print("ready", health["revision"], "wait_ms", round(1000*(time.monotonic()-start)))
    try:
        get("/private")
    except HTTPError as error:
        assert error.code == 404
    else:
        raise AssertionError("Public release exposed private mode")
    assert b"AskSarn" in get("/")
    assert get("/demo/travel-policy-chat.pdf").startswith(b"%PDF")
    answer = json.loads(get("/ask", question="กลับจากเดินทางแล้วต้องยื่นเบิกภายในกี่วัน"))
    assert answer["page_number"] == 2 and "30" in answer["quote"]
    assert json.loads(get("/ask", question="พาสัตว์เลี้ยงไปด้วยได้ไหม"))["status"] == "no_evidence"
    for scope, expected in [("travel", {"travel"}), ("training", {"training"}),
                            ("all", {"travel", "training"})]:
        hits = json.loads(get("/search", scope=scope, question="การเบิกค่าเดินทาง"))["results"]
        assert {h["document_id"] for h in hits} == expected
        for h in hits:
            days = "15 วัน" if h["document_id"] == "training" else "30 วัน"
            assert days in h["excerpt"] and h["page"] == 2
            assert get(h["pdf"]).startswith(b"%PDF")
    documents = json.loads(get("/documents"))
    assert [doc["id"] for doc in documents] == [
        "japanese-cookbook", "coffee-machine-manual", "annual-financial-report",
        "travel", "training",
    ]
    for doc in documents[:3]:
        hits = json.loads(get("/search", scope=doc["id"], question=doc["suggestions"][0]))["results"]
        assert hits and all(hit["document_id"] == doc["id"] and hit["pdf"] == doc["url"] for hit in hits)
        assert get(doc["url"]).startswith(b"%PDF")
    for doc in documents[:3]:
        assert len(doc["discovery"]) >= 3
        for item in doc["discovery"]:
            assert item["revision"] in doc["url"]
            assert item["url"] == f"{doc['url']}#page={item['page']}"
    try:
        get("/upload-beta")
    except HTTPError as error:
        assert error.code == 404
    print("Release smoke passed")
