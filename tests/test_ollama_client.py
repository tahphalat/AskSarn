from io import BytesIO
import json
from unittest.mock import Mock

import pytest

from ollama_client import OllamaClient


def test_sends_json_mode_chat_to_localhost(monkeypatch):
    connection = Mock()
    content = '{"status":"no_evidence"}'
    response = BytesIO(json.dumps({"message": {"content": content}}).encode())
    response.status = 200
    connection.getresponse.return_value = response
    connect = Mock(return_value=connection)
    monkeypatch.setattr("ollama_client.HTTPConnection", connect)

    assert OllamaClient(timeout=42)("system", "payload") == content
    connect.assert_called_once_with("127.0.0.1", 11434, timeout=42)
    method, path, body, headers = connection.request.call_args.args
    assert (method, path, headers) == ("POST", "/api/chat", {"Content-Type": "application/json"})
    assert json.loads(body) == {
        "model": "gemma3:4b", "stream": False, "format": "json",
        "options": {"temperature": 0},
        "messages": [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "payload"},
        ],
    }
    connection.close.assert_called_once()


def test_http_error_does_not_follow_redirect_or_leak_connection(monkeypatch):
    connection = Mock()
    connection.getresponse.return_value.status = 302
    monkeypatch.setattr("ollama_client.HTTPConnection", Mock(return_value=connection))

    with pytest.raises(OSError, match="HTTP 302"):
        OllamaClient()("system", "payload")
    assert connection.request.call_count == 1
    connection.close.assert_called_once()
