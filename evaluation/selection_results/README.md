# PR4.7 · Can a short verbatim passage answer the question?

Experimental development results on AskSarn-Selectable v1, based on f512338. The commit in runs.json is the parent application revision at measurement time. Use this report's Git revision for the experimental code. No hosted inference, holdout, production default change or human judgments.

## Portfolio comparison

Each arm used 60 serial local TestClient requests through private upload, scoped to one original PDF. Labels are used for scoring after predictions. Diagnostic probes are excluded. Times are request p50/p95 in ms including API, ranking observation, selection and related search, excluding upload, startup and network. Single-run timings are descriptive.

| Arm | Hit / complete @3 of 42 | Correct answerable | Correct abstentions | Unsupported | Overall correct | ms |
|---|---|---|---|---|---|---|
| A PR4 rules, .25 | 10 / 9 | 0/42 | 18/18 | 0/18 | 18/60 | 2.96 / 3.86 |
| B same rules, positive overlap top three | 41 / 40 | 0/42 | 18/18 | 0/18 | 18/60 | 5.20 / 8.04 |
| C rank passages without a gate | 41 / 40 | 15–42/42 | 0/18 | 18/18 | 15–42/60 | 7.33 / 39.72 |
| D gated passages | 41 / 40 | 14–16/42 | 18/18 | 0/18 | 32–34/60 | 7.03 / 8.89 |

[Metrics](metrics.csv) includes counts, percentages, coverage, precision bounds, multi-fact completeness, latency and document/type slices. [Changes](changes.csv) tracks paired outcomes. [Review](review.csv) includes actual quotes, expected facts, citations and automatic decisions. [Raw runs](runs.json) retain synthetic pages and scores. Session links expire after cleanup. Verify against the bundled PDF, page and stored revision.

## What changes

Private upload parses physical pages into session-owned records. The API resolves the selected document before either strategy runs. A uses the original two whole-question patterns for travel deadlines and approval. A question outside those patterns abstains before any supporting sentence can be selected. Related search independently displays matches. B changes candidates only. No dev question matches either original pattern.

C and D use the same three positive-overlap pages as B. The runner checks those rankings per question and checks A against the official run. The fourth strategy is available via ASKSARN_ANSWER=extractive in local private mode. Its related results also use positive overlap. Public /ask remains unchanged.

Rank original lines and adjacent pairs by query trigram coverage divided by square root of compact passage length. Remove common interrogatives from query matching. Keep a preceding explicit conditional line attached where recognized. D requires at least half of the remaining query trigrams on a line for each recognized conjunct. Check stated numbers, common requested units, numeric requests and some polarity markers. Return an exact contiguous slice and let the existing session route construct the versioned citation. The one-quote, one-page contract supports adjacent facts but cannot represent separate pages. No label-selected parameter search was performed. The half-coverage heuristic is provisional. No leave-one-document-out tuning or independent validation is claimed.

## Audit and limitations

The scorer checks filename, physical page, revision URL and verbatim inclusion separately from semantic correctness. Exact normalized full reference plus every labeled span and valid provenance auto-confirms a positive. A valid non-exact quote needs review, including extra context or alternative wording. Negative questions answered are incorrect. Errors never count as abstentions. Bounds treat pending as all wrong or all correct. Citation provenance alone cannot establish correctness. All 60 C quotes and all 16 D quotes passed provenance. No execution errors.

D recovered 14 confirmed answers over B. D1-01 preserves 12 working days. D4-04 and D5-02 avoid C's heading-only choices. D lost C's confirmed D1-04, D4-05 and D6-01. It abstained on every paraphrase and multi-fact question despite complete retrieval on 11/12 and 5/6 respectively. C's broad upper bound is deliberately loose. For example D2-07 supplies only the approver and D4-07 omits pickup. No human review has been applied.

Assistant inspection only: D4-03 includes a heading plus the deadline, start event and working-day unit. D3-03 repeats a heading with the outpatient amount and per-visit unit. Both look supported but remain pending. Review all 27 pending C and 2 pending D rows against the original pages. Do not treat guesses as human verdicts.

The gate can confuse actors, attach a number to the wrong condition, accept a related heading, miss paraphrases, or drop exceptions across lines. Thai text layout and segmentation matter. Synthetic documents are small and already seen. Keep D opt-in. A later hosted comparison is justified for semantic coverage and abstention on identical candidates. Require provenance checks, full-fact review, privacy consent and separate latency/cost/error reporting before adoption.

## Windows PowerShell from the repository root

```powershell
py -3.12 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements-test.txt
& $py -X utf8 -m evaluation.selection --out evaluation/runs/my-selection
& $py -m pytest -q tests/test_extractive.py
$env:ASKSARN_PRIVATE = "1"
$env:ASKSARN_ANSWER = "extractive"
& $py -m uvicorn app:app --host 127.0.0.1 --port 8010 --workers 1 --no-proxy-headers --no-access-log
```

Open http://127.0.0.1:8010/private and upload evaluation/private_upload_dev/pdf/leave.pdf. Ask “พนักงานประจำได้พักร้อนปีละกี่วัน” and check page 1. Try a paraphrase. Stop with Ctrl+C. Remove the strategy variable and restart to restore rules. A restart clears uploads.

```powershell
Remove-Item Env:ASKSARN_ANSWER,Env:ASKSARN_PRIVATE -ErrorAction SilentlyContinue
& $py -X utf8 -m evaluation.selection --score-only --out evaluation/runs/my-selection
```

Before rescoring edit human_verdict only for pending rows in the run's UTF-8 review.csv. Use correct or incorrect after checking every requested fact, actor, timing, unit, negation and citation. Leave uncertain rows blank. Recomputed decisions appear in scored.csv, changes.csv and metrics.csv. Copy the saved report to a scratch directory before reviewing historical predictions.
