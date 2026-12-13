"""Public sample-document Gemini mode. Default off and separately opt-in."""
from __future__ import annotations

import os
import threading
import time
from collections import deque
from contextlib import contextmanager

import gemini
from gemini import public_enabled


class LimitError(Exception):
    def __init__(self, code: str, retry_after: int = 60):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


class ProviderError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _env_int(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        value = default
    return min(max(value, low), high)


class PublicLimiter:
    """In-memory limits for one process. Reset on restart and not shared by workers."""

    def __init__(self):
        self.lock = threading.Lock()
        self.clients: dict[str, deque[float]] = {}
        self.active = 0
        self.total = 0

    def settings(self):
        return dict(
            rpm=_env_int("ASKSARN_PUBLIC_GEMINI_RPM", 6, 1, 120),
            concurrency=_env_int("ASKSARN_PUBLIC_GEMINI_CONCURRENCY", 2, 1, 8),
            budget=_env_int("ASKSARN_PUBLIC_GEMINI_MAX_CALLS", 200, 1, 100000),
        )

    def acquire(self, client: str):
        now = time.monotonic()
        with self.lock:
            limits = self.settings()
            if self.total >= limits["budget"]:
                raise LimitError("budget_exhausted", 3600)
            if self.active >= limits["concurrency"]:
                raise LimitError("busy", 5)
            cutoff = now - 60
            for key, hits in list(self.clients.items()):
                while hits and hits[0] <= cutoff:
                    hits.popleft()
                if not hits:
                    del self.clients[key]
            queue = self.clients.setdefault(client, deque())
            if len(queue) >= limits["rpm"]:
                raise LimitError("rate_limited", max(1, int(queue[0] + 60 - now) + 1))
            queue.append(now)
            self.active += 1
            self.total += 1

    def release(self):
        with self.lock:
            self.active = max(0, self.active - 1)

    @contextmanager
    def generation(self, client):
        self.acquire(client)
        try:
            yield
        finally:
            self.release()


def ready():
    return gemini.public_enabled() and gemini.configuration_error(public=True) is None


def client_key(request):
    return request.client.host if request.client else "unknown"


def answer(question: str, doc, scope: str, limiter: PublicLimiter, client: str):
    result = gemini.ask(question, doc, consent=True, public=True,
                        generation=limiter.generation(client))

    if result["status"] == "error":
        raise ProviderError(result["diagnostics"].get("error") or "unavailable")

    if result["status"] == "no_evidence":
        return dict(status="no_evidence", quote=None, source_filename=None,
                    page_number=None, answer="", evidence=[], mode="gemini")

    url = f"/documents/{scope}/{doc.revision}"
    evidence = []
    for item in result["evidence"]:
        page = item["page_number"]
        evidence.append(dict(
            document_id=scope, revision=doc.revision, filename=doc.filename,
            page=page, excerpt=item["quote"], pdf=url,
            url=f"{url}#page={page}", citation=f"{url}#page={page}",
        ))
    first = evidence[0] if evidence else {}
    return dict(
        status="answered",
        quote=result["answer"],
        answer=result["answer"],
        source_filename=first.get("filename"),
        page_number=first.get("page"),
        evidence=evidence,
        mode="gemini",
    )
