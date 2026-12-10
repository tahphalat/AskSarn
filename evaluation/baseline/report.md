# Private upload development baseline

8c9ffb4733f235b058d6655664768c1af521e3f5

Documents 5/6, searchable pages 19/34. Zero denominators mean unavailable.

|Group|Correct|Any evidence @1|Any @3|Complete @3|False abstentions|Pending|Errors|
|---|---|---|---|---|---|---|---|
|All|15/60|14/42|14/42|14/42|35/42|0|10|
|equipment.pdf|3/10|2/7|2/7|2/7|7/7|0|0|
|handbook.pdf|0/10|0/7|0/7|0/7|0/7|0|10|
|leave.pdf|3/10|1/7|1/7|1/7|7/7|0|0|
|medical.pdf|3/10|3/7|3/7|3/7|7/7|0|0|
|meeting.pdf|3/10|4/7|4/7|4/7|7/7|0|0|
|remote.pdf|3/10|4/7|4/7|4/7|7/7|0|0|
|direct|0/24|13/24|13/24|13/24|20/24|0|4|
|multi_fact|0/6|1/6|1/6|1/6|5/6|0|1|
|paraphrase|0/12|0/12|0/12|0/12|10/12|0|2|
|unanswerable|15/18|0/0|0/0|0/0|0/0|0|3|

## overall

- correct = 15/60
- upper = 15/60
- pending = 0
- errors = 10
- answerable = 0/42
- answerable_upper = 0/42
- available = 43/51
- false_abstention = 35/42
- abstention_precision = 15/50
- abstention_recall = 15/18
- unsupported_on_unanswerable = 0/18
- incorrect = 35
- unsupported_per_emitted = 0/0
- citation_provenance = 0/0
- exact_proxy = 0/42
- complete_cited = 0/42
- page_hit1 = 14/42
- all_pages1 = 13/42
- hit1 = 14/42
- complete1 = 13/42
- spans1 = 14/51
- page_hit3 = 14/42
- all_pages3 = 14/42
- hit3 = 14/42
- complete3 = 14/42
- spans3 = 15/51

## failures

- false abstention = 14
- retrieval miss = 21
- pass = 15
- ingestion failure = 10

## ingestion_ms

- equipment.pdf = 341.2367
- handbook.pdf = 525.1187
- leave.pdf = 437.976
- medical.pdf = 301.1925
- meeting.pdf = 272.2913
- remote.pdf = 298.247

## upload

- n = 6
- p50 = 301.1925
- p95 = 525.1187

## request

- n = 50
- p50 = 2.986
- p95 = 6.2437

## retrieval

- n = 50
- p50 = 0.0919
- p95 = 0.1505

## Additional leave probes (excluded)

ป่วยกี่วันถึงต้องใช้ใบรับรองแพทย์

[]
{'status': 'no_evidence', 'quote': None, 'source_filename': None, 'page_number': None}

เมื่อป่วยติดต่อกันตั้งแต่กี่วันทำงาน ให้แนบใบรับรองแพทย์

[(2, 0.5994)]
{'status': 'no_evidence', 'quote': None, 'source_filename': None, 'page_number': None}

Local TestClient milliseconds. See evaluation/README.md for scoring, timing and limitations.
