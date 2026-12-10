"""Experimental Thai passage selection. All matching transforms are temporary."""
import re
import unicodedata

import answer
from retrieve import _trigrams

ASK = re.compile(r"เท่าไหร่|เท่าไร|กี่|เมื่อไร|เมื่อไหร่|อย่างไร|อะไร|ที่ไหน|ใคร|หรือไม่|ไหม|ใด|ไหน")
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
UNIT = re.compile(r"กี่(วันทำงาน|วันปฏิทิน|วัน|เดือน|ปี|ชั่วโมง|นาที|บาท|คน|ครั้ง|เมตร|กิโลกรัม)")
JOIN = re.compile(r"และ|พร้อมทั้ง")
MIN_COVERAGE = 0.5


def compact(text):
    return "".join(unicodedata.normalize("NFC", text).casefold().split()).translate(
        str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789"))


def passages(text):
    # Contiguous slices retain original whitespace and punctuation.
    lines = list(re.finditer(r"[^\r\n]+", text))
    def starts_condition(i):
        return re.match(r"\s*(ถ้า|หาก|กรณี|ยกเว้น)", lines[i].group())

    for i, line in enumerate(lines):
        if i and starts_condition(i-1):
            continue
        if not starts_condition(i) or i+1 == len(lines):
            yield line.group()
        if i+1 < len(lines) and not starts_condition(i+1):
            yield text[line.start():lines[i+1].end()]


def overlap(query, text):
    terms = _trigrams(ASK.sub(" ", query))
    return len(terms & _trigrams(text)) / max(1, len(terms))


def sufficient(query, text):
    if not query or overlap(query, text) < MIN_COVERAGE:
        return False
    if not set(NUMBER.findall(query)) <= set(NUMBER.findall(text)):
        return False
    if re.search("กี่|เท่าไร|เท่าไหร่", query) and not NUMBER.search(text):
        return False
    if any(not re.search(r"\d+" + unit, text) for unit in UNIT.findall(query)):
        return False
    if re.search("ไหม|หรือไม่", query) and not re.search("ได้|ห้าม|ไม่|อนุญาต|ต้อง", text):
        return False
    return True


def choose(question, candidates, *, gated=True):
    query = compact(question).rstrip("?？")
    best = None
    for hit in candidates:
        for quote in passages(hit.text):
            text = compact(quote)
            if gated:
                # A number on an unrelated adjacent line cannot fill a missing slot.
                lines = [compact(line) for line in quote.splitlines()]
                if not all(any(sufficient(part, line) for line in lines)
                           for part in JOIN.split(query)):
                    continue
            # Prefer short, focused evidence. Stable ties retain the page ranking.
            score = overlap(query, text) / max(1, len(text)) ** 0.5
            if best is None or score > best[0]:
                best = score, answer.Answer("answered", quote, hit.source_filename, hit.page_number)
    return best[1] if best else answer.Answer("no_evidence")


def extract(question, records):
    return choose(question, answer.retrieve(question, records, min_score=0)[:3])
