"""Targeted manual smoke test; eight or fewer real requests, no retries."""
import os
import json
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
import gemini
from evaluation.gemini_run import load_local
from tests.discovery_fixture import synthetic_pdf


def main():
    load_local(app.ROOT)
    os.environ.update(ASKSARN_PUBLIC_GEMINI="1", ASKSARN_ALLOW_CLOUD="1",
                      ASKSARN_PUBLIC_GEMINI_TIMEOUT="30", ASKSARN_PUBLIC_GEMINI_RPM="12",
                      ASKSARN_UPLOAD_BETA="1", ASKSARN_UPLOAD_CODE="synthetic-smoke")
    if gemini.configuration_error(public=True):
        raise SystemExit("Gemini configuration unavailable")
    attempts = []
    original = gemini.post

    def counted(body, **kwargs):
        if len(attempts) >= 8:
            raise AssertionError("Smoke request limit")
        attempts.append(None)
        try:
            status, raw, *rest = result = original(body, **kwargs)
            usage = json.loads(raw).get("usageMetadata", {}) if status == 200 else {}
            attempts[-1] = {"http": status, "tokens": usage.get("totalTokenCount")}
            return result
        except OSError as error:
            attempts[-1] = {"error": type(error).__name__}
            raise

    def check(result, scope, doc):
        data = result.json()
        print(scope, result.status_code, data.get("status"), "evidence", len(data.get("evidence", [])))
        if data.get("status") == "answered":
            for item in data["evidence"]:
                page = next(r.page.text for r in doc.records if r.page.page_number == item["page"])
                assert item.get("excerpt", item.get("quote")) in page
        return data

    with patch.object(gemini, "post", counted), TestClient(app.app) as client:
        for item in client.get("/documents").json():
            scope = item["id"]
            doc = app.app.state.docs[scope]
            payload = {"scope": scope, "question": "ทำไรได้บ้าง"}
            first = check(client.post("/ask", json=payload), scope, doc)
            before = len(attempts)
            if first.get("status") == "answered":
                for question in ("ถามอะไรได้บ้าง",):
                    assert client.post("/ask", json=dict(payload, question=question)).json() == first
                assert len(attempts) == before
                overview = check(client.post("/ask", json=dict(payload, question="เอกสารนี้เกี่ยวกับอะไร")), scope, doc)
                if overview.get("status") == "answered" and doc.discovery is not None:
                    before = len(attempts)
                    assert client.post("/ask", json=dict(payload, question="เอกสารนี้เกี่ยวกับอะไร")).json() == overview
                    assert len(attempts) == before
        headers = {"Origin": "http://testserver", "X-AskSarn": "beta"}
        assert client.post("/upload-beta/session", headers=headers,
                           json={"code": "synthetic-smoke"}).status_code == 200
        uploaded = client.post("/upload-beta/document",
                               headers=dict(headers, **{"Content-Type": "application/pdf"}),
                               content=synthetic_pdf())
        assert uploaded.status_code == 200, uploaded.text
        key = uploaded.json()["id"]
        doc = next(iter(app.app.state.beta.sessions.values())).doc
        payload = {"question": "เอกสารนี้เกี่ยวกับอะไร", "cloud_consent": True}
        endpoint = "/upload-beta/ask/" + key
        first = check(client.post(endpoint, json=payload, headers=headers), "pollinator-garden", doc)
        if first.get("status") == "answered":
            before = len(attempts)
            assert client.post(endpoint, json=dict(payload, question="ถามอะไรได้บ้าง"),
                               headers=headers).json() == first
            assert len(attempts) == before
        for scope, question in [("travel", "ต้องยื่นเบิกภายในกี่วัน"),
                                ("coffee-machine-manual", "แรงดันปั๊มสูงสุดเท่าใด")]:
            result = client.post("/ask", json={"scope": scope, "question": question})
            check(result, scope, app.app.state.docs[scope])
            assert result.json().get("mode") != "discovery"
    print("API attempts", len(attempts), attempts)


if __name__ == "__main__":
    main()
