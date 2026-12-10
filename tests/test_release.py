import pytest
from fastapi.testclient import TestClient

import app


def test_readiness_and_disabled_routes(monkeypatch):
    monkeypatch.setenv("RENDER_GIT_COMMIT", "test-revision")
    with TestClient(app.app) as client:
        assert client.get("/health").json() == {"status": "ready", "revision": "test-revision"}
        for path in ("/upload", "/private/upload", "/llm"):
            assert client.post(path).status_code == 404
    assert client.get("/health").status_code == 503


def test_second_document_failure_is_safe(monkeypatch, tmp_path):
    monkeypatch.setattr(app, "TRAINING_PDF", tmp_path / "private-name.pdf")
    with pytest.raises(FileNotFoundError, match="document=training") as failure:
        with TestClient(app.app):
            pytest.fail("Startup should fail")
    assert "private-name" not in str(failure.value)
    assert not app.app.state.ready
