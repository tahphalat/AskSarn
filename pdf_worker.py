"""One PDF per child process. Only bounded JSON leaves the parser."""
import json
import logging
import sys
from io import BytesIO

from pypdf import PdfReader

from ingest import extract_pages


def limit_memory():
    limit = 512 * 1024 * 1024
    if sys.platform.startswith("linux"):
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    elif sys.platform == "win32":
        # Windows x64 JOBOBJECT_EXTENDED_LIMIT_INFORMATION, process commit cap.
        import ctypes as c
        from ctypes import wintypes as w

        class Basic(c.Structure):
            _fields_ = [("times", c.c_longlong * 2), ("flags", w.DWORD),
                        ("working_set", c.c_size_t * 2), ("active", w.DWORD),
                        ("affinity", c.c_size_t), ("priority", w.DWORD * 2)]

        class Extended(c.Structure):
            _fields_ = [("basic", Basic), ("io", c.c_ulonglong * 6),
                        ("process", c.c_size_t), ("remaining", c.c_size_t * 3)]

        kernel = c.WinDLL("kernel32")
        kernel.CreateJobObjectW.restype = w.HANDLE
        job = w.HANDLE(kernel.CreateJobObjectW(None, None))
        info = Extended()
        info.basic.flags = 0x100
        info.process = limit
        if not (job and kernel.SetInformationJobObject(job, 9, c.byref(info), c.sizeof(info))
                and kernel.AssignProcessToJobObject(job, w.HANDLE(-1))):
            raise RuntimeError("memory limit unavailable")
    else:
        raise RuntimeError("unsupported worker platform")


def extract():
    logging.disable(logging.CRITICAL)
    limit_memory()
    reader = PdfReader(BytesIO(sys.stdin.buffer.read()), strict=True)
    if reader.is_encrypted:
        return {"error": "ไม่รองรับ PDF ที่เข้ารหัส"}
    if len(reader.pages) > 50:
        return {"error": "จำกัด 50 หน้า"}
    pages = []
    total = 0
    for page in extract_pages(reader, allow_partial=True):
        text = page.text
        total += len(text)
        if total > 500_000:
            return {"error": "ข้อความยาวเกิน 500,000 ตัวอักษร กรุณาแบ่งไฟล์"}
        pages.append(text)
    return {"pages": pages}


if __name__ == "__main__":
    print(json.dumps(extract()))
