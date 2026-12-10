# Private upload development baseline

20bb931ddec89e5b09d8221b11ce6b9dbfc4294b

Official retrieval uses actual ranked candidates after 0.25. The separate replay recomputes positive overlaps without that cutoff. Only final answers count for correctness. Development data cannot establish generalization.

Documents 6/6, searchable pages 34/34. Zero denominators mean unavailable.

|Group|Correct|Any evidence @1|Any @3|Complete @3|False abstentions|Pending|Errors|
|---|---|---|---|---|---|---|---|
|All|18/60|10/42|10/42|9/42|42/42|0|0|
|equipment.pdf|3/10|1/7|1/7|1/7|7/7|0|0|
|handbook.pdf|3/10|1/7|1/7|1/7|7/7|0|0|
|leave.pdf|3/10|1/7|1/7|1/7|7/7|0|0|
|medical.pdf|3/10|3/7|3/7|3/7|7/7|0|0|
|meeting.pdf|3/10|3/7|3/7|2/7|7/7|0|0|
|remote.pdf|3/10|1/7|1/7|1/7|7/7|0|0|
|direct|0/24|9/24|9/24|9/24|24/24|0|0|
|multi_fact|0/6|1/6|1/6|0/6|6/6|0|0|
|paraphrase|0/12|0/12|0/12|0/12|12/12|0|0|
|unanswerable|18/18|N/A (0/0)|N/A (0/0)|N/A (0/0)|N/A (0/0)|0|0|

## overall

- always_abstain = 18/60
- correct = 18/60
- upper = 18/60
- pending = 0
- errors = 0
- answerable = 0/42
- answerable_upper = 0/42
- available = 51/51
- false_abstention = 42/42
- abstention_precision = 18/60
- abstention_recall = 18/18
- unsupported_on_unanswerable = 0/18
- incorrect = 42
- unsupported_per_emitted = N/A (0/0)
- citation_provenance = N/A (0/0)
- exact_proxy = 0/42
- complete_cited = 0/42
- page_hit1 = 10/42
- all_pages1 = 9/42
- hit1 = 10/42
- complete1 = 9/42
- spans1 = 10/51
- page_hit3 = 10/42
- all_pages3 = 9/42
- hit3 = 10/42
- complete3 = 9/42
- spans3 = 10/51

## pre_threshold_replay

- page_hit1 = 35/42
- all_pages1 = 29/42
- hit1 = 35/42
- complete1 = 29/42
- spans1 = 37/51
- page_hit3 = 41/42
- all_pages3 = 40/42
- hit3 = 41/42
- complete3 = 40/42
- spans3 = 49/51

## failures

- retrieval miss = 32
- false abstention = 9
- pass = 18
- incomplete retrieval = 1

## ingestion_ms

- equipment.pdf = 326.9288
- handbook.pdf = 405.0325
- leave.pdf = 323.9349
- medical.pdf = 300.6684
- meeting.pdf = 296.2318
- remote.pdf = 300.9603

## upload

- n = 6
- p50 = 300.9603
- p95 = 405.0325

## request

- n = 60
- p50 = 4.8577
- p95 = 7.4447

## retrieval

- n = 60
- p50 = 0.1794
- p95 = 0.6738

## Additional leave probes (excluded)

ป่วยกี่วันถึงต้องใช้ใบรับรองแพทย์

[]
{'status': 'no_evidence', 'quote': None, 'source_filename': None, 'page_number': None}

เมื่อป่วยติดต่อกันตั้งแต่กี่วันทำงาน ให้แนบใบรับรองแพทย์

[(2, 0.4861)]
{'status': 'no_evidence', 'quote': None, 'source_filename': None, 'page_number': None}

Local TestClient milliseconds. See evaluation/README.md for scoring, timing and limitations.
