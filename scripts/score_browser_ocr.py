"""Score frozen browser transcriptions separately, without loading the app."""
import argparse
import json
from pathlib import Path
import re
import unicodedata


def clean(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", text))


def distance(a, b):
    """Unit-cost Levenshtein distance in Unicode code points."""
    if not b:
        return len(a)
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(new[-1] + 1, row[j] + 1, row[j-1] + (x != y)))
        row = new
    return row[-1]


def score(raw, truth):
    records = {}
    for line in raw.read_text(encoding="utf8").splitlines():
        record = json.loads(line)
        key = Path(record["file"]).stem
        if key in records:
            raise ValueError("Duplicate file")
        records[key] = record
    keys = {p.stem for p in truth.glob("*.json")}
    if not keys or keys != set(records):
        raise ValueError("Expected exactly one truth file per PDF and one capture per truth file")
    errors = chars = correct = facts = absent = unexpected = 0
    for key in sorted(keys):
        rows = json.loads((truth / (key + ".json")).read_text(encoding="utf8"))
        pages = records[key]["pages"]
        observed = {p["page"]: p for p in pages}
        if len(observed) != len(pages) or [r["page"] for r in rows] != list(range(1, len(rows)+1)):
            raise ValueError("Duplicate or unordered physical page")
        for row in rows:
            if row["kind"] in ("native", "blank"):
                continue
            page = row["page"]
            absent += page not in observed
            item = observed.pop(page, {})
            text = item.get("text", "")
            ref = clean(row["text"])
            if not ref or not all(row["facts"]):
                raise ValueError("Invalid reference or empty fact")
            edits = distance(ref, clean(text))
            hits = sum(bool(re.search(r"(?<!\d)" + re.escape(f) + r"(?!\d)", text))
                       for f in row["facts"])
            errors += edits
            chars += len(ref)
            correct += hits
            facts += len(row["facts"])
            print(key, page, row["kind"], item.get("confidence", "missing"),
                  f"CER {edits}/{len(ref)} ({edits/len(ref):.2%})", f"facts {hits}/{len(row['facts'])}")
        unexpected += len(observed)
    print(f"Total CER {errors}/{chars} ({errors/chars:.2%})" if chars else "No OCR references",
          f"facts {correct}/{facts}", f"missing {absent}", f"unexpected {unexpected}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--truth", type=Path, required=True)
    args = parser.parse_args()
    score(args.raw, args.truth)
