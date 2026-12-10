"""Local Ollama client for the offline AskSarn experiment."""

from dataclasses import dataclass
from http.client import HTTPConnection
import json


@dataclass(frozen=True)
class OllamaClient:
    timeout: float = 120.0
    model: str = "gemma3:4b"

    def __call__(self, instruction: str, payload: str) -> str:
        body = json.dumps({
            "model": self.model,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0},
            "messages": [
                {"role": "system", "content": instruction},
                {"role": "user", "content": payload},
            ],
        }).encode("utf-8")
        connection = HTTPConnection("127.0.0.1", 11434, timeout=self.timeout)
        try:
            connection.request("POST", "/api/chat", body, {"Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status != 200:
                raise OSError(f"Ollama returned HTTP {response.status}")
            return json.loads(response.read())["message"]["content"]
        finally:
            connection.close()
