"""Static, network-denied OCR sibling of the PDF frame. No document inputs."""
import base64
import hashlib
import json
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException, Response

ROOT = Path(__file__).parent / "ocr-local"
PINS = {
    "tesseract-core-lstm.js": "6510efc4e8b45c5465df30679b9911ffe0071cd2ee982fa064e6f5136ef2de85",
    "tesseract-core-lstm.wasm": "66b17df6e20c5329a17ffa9c202a47eaa3e32500b253d4c7f38e7f2bc01457c3",
    "tha.traineddata": "294227cc2d1292b0acb28d61d4115c88252b96d466ca90b417cf4cf0c67bf07c",
}


@lru_cache(maxsize=3)
def verified(name):
    data = (ROOT / "vendor" / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != PINS[name]:
        raise HTTPException(503, "ข้อมูล OCR ไม่ถูกต้อง")
    return data


@lru_cache(maxsize=1)
def frame():
    # Only these immutable bytes can become executable. Never accept worker
    # source, URLs, model names or paths from a message or query parameter.
    worker = verified("tesseract-core-lstm.js").decode() + "\n" + (ROOT / "worker.js").read_text()
    boot = (ROOT / "boot.js").read_text().replace("__WORKER__", json.dumps(worker).replace("<", "\\u003c"))
    digest = base64.b64encode(hashlib.sha256(boot.encode()).digest()).decode()
    policy = ("default-src 'none'; connect-src 'none'; worker-src blob:; "
              f"script-src 'sha256-{digest}' 'wasm-unsafe-eval'; "
              "base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox allow-scripts")
    return f'<!doctype html><meta charset="utf-8"><script>{boot}</script>', policy


def asset(name):
    headers = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
               "Cross-Origin-Resource-Policy": "same-origin"}
    if name == "frame.html":
        html, policy = frame()
        headers["Content-Security-Policy"] = policy
        return Response(html, media_type="text/html", headers=headers)
    if name == "licenses.txt":
        notices = ("Tesseract.js-core 7.0.0 (non-SIMD LSTM)\n" +
                   (ROOT / "vendor/LICENSE-core").read_text() +
                   "\nTesseract tessdata_fast 4.1.0 (tha)\n" +
                   (ROOT / "vendor/LICENSE-tha").read_text())
        return Response(notices, media_type="text/plain", headers=headers)
    if name == "review.mjs":
        return Response((ROOT / name).read_bytes(), media_type="text/javascript", headers=headers)
    if name in ("tesseract-core-lstm.wasm", "tha.traineddata"):
        return Response(verified(name), media_type="application/octet-stream", headers=headers)
    raise HTTPException(404)
