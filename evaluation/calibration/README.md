# PR4.6 · How much evidence does the cutoff discard?

On AskSarn-Selectable dev v1 (application e2eae0e), we hypothesized that ranking often succeeds before the 0.25 filter. This is development analysis on six seen documents. No independent generalization claim.

[Measured grid](measurements.md) · [All slices](groups.csv) · [Per-query rankings](cases.csv) · [Document folds](folds.csv)

## Reproduce from the repository root

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -X utf8 -m evaluation.calibrate --out evaluation/runs/calibration
.\.venv\Scripts\python.exe -m pytest -q tests/test_calibration.py
```

Run serially. Only synthetic data is used. The runner verifies input hashes and replays the real private upload and question routes, one session per document. It checks the complete saved thresholded rankings and answers against fresh outputs, and checks pre/post counts against PR4.5. The zero-cutoff ranking filtered at 0.25 exactly reproduced every observed candidate. The experiment injects the selected configuration only during a second full API pass and restores the functions afterwards. No baseline or serving defaults change.

NFC, case folding and whitespace removal operate on a copy. Unique consecutive three-character strings form sets. Binary cosine is shared set size divided by the geometric mean of the two sizes. Zero overlap never qualifies, even at zero threshold. Scores equal to the cutoff qualify. Descending score ties use filename, physical page and text in retrieve. Catalog carries document IDs separately and breaks cross-document ties by ID. The original answerer sees all qualifying pages before rule matching. Related search independently shows at most three. Experimental select(query, records, threshold, k) caps both paths for this single-document test. Five is an offline ranking diagnostic only.

## Reading the measurements

Eleven thresholds in steps of 0.025 and k of 1, 3 and 5 use identical evidence matching. Hit needs any labeled span on its original file/page. Complete needs every span. Spans is micro recall. MRR@k averages reciprocal first matching rank over answerable cases with zero for misses. Fraction sums returned pages over available pages across queries. Score and latency columns give min/nearest-rank median/p95/max. Scores cover returned pages on unanswerables. Empty sets are unavailable. Timing measures one in-memory retrieval and slice per question per configuration on Windows Python 3.12, excluding upload, API and answers. Sub-millisecond differences are noisy.

| Single scope | Official 0.25 @3 | Experimental positive overlap @3 |
|---|---:|---:|
| Any evidence | 10/42 | 41/42 |
| Complete | 9/42 | 40/42 |
| Spans | 10/51 | 49/51 |
| MRR | .2381 | .8968 |
| Pages returned | 10/340 | 177/340 |
| Negative questions with results | 0/18 | 18/18 |
| Final correct | 18/60 | 18/60 |

All 60 final decisions still abstain. No errors or unsupported final answers. Both runs tie always-abstain. The travel-only rules cannot recognize these questions. Related passages are search leads only. Preserve the distinction between candidate admission and answer sufficiency.

| Document | Pages | Mean fraction shown @3 | Complete @3 |
|---|---:|---:|---:|
| equipment | 4 | 75% | 6/7 |
| handbook | 15 | 20% | 6/7 |
| leave | 3 | 93.3% | 7/7 |
| medical | 5 | 58% | 7/7 |
| meeting | 3 | 100% | 7/7 |
| remote | 4 | 75% | 7/7 |

See groups.csv for every k, document and type. Positive overlap @3 covers direct 24/24, paraphrase 11/12 and multi-fact 5/6 completely (13/14 multi-fact spans). Physical document order takes the first k pages irrespective of overlap. Complete counts at k=1/3/5 are 10/32/38 versus ranked 29/40/41. The gain shrinks from 19 to 8 to 3 questions. Meeting returns the whole document at three. The separate pool diagnostic reads all 34 synthetic pages directly from disk, without accessing other private sessions or changing API scope. Only the designated file earns credit. Complete @3 drops to 33/42, with any evidence 35/42. This wider scope has no additional cross-file relevance labels.

## Decision and error review

Among configurations within one complete question of the best, minimize total pages, then prefer more complete hits, smaller k and higher cutoff. This exploratory cost rule favors positive overlap @3 in every five-document training fold. Pooled left-out results are 40/42 complete. The folds share data and the rule was designed on this development set. No adaptive complexity is justified yet.

At five, one extra complete case costs 53 additional pages. At 0.05 and three, 36/42 are complete with 121 pages, including 36 negative pages. The selected setting recovers 31 complete questions over the control without losing a complete hit. D4-07 still misses collection instructions on page 3 at three, recovered at five. D6-06 misses the training budget on handbook page 8 even at five.

Negative review (qualitative, no passage-level relevance gold): all 18 receive three pages each, 54 total. Scores range 0.0129–0.1906, median 0.0755, p95 0.1833. Some passages are related but insufficient. D1-10 retrieves the certificate requirement without a digital signature rule. D5-09 retrieves the room description without HDMI inventory. D4-09 gives a return deadline without a fine. Others are incidental: D2-09 retrieves internet outage instructions for a reimbursement amount, and D4-08 ranks request creation above collection. This is a real context-volume regression even though no false answers were emitted.

Keep positive overlap @3 as the experimental candidate for evidence supply. Keep public 0.25 unchanged pending broader relevance and safety checks. Next test answer sufficiency against frozen candidates, especially silence, partial facts and wrong conditions. Require better complete cited answers while tracking unsupported answers and abstentions separately.
