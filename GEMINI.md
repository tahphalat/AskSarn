# PR5.1 · Local Gemini experiment

The public demo stays rule-based. Only the private loopback route supports Gemini.
Use synthetic data only. The default is offline. See the [live development report](evaluation/phase5_results/README.md) separately from mocked tests.

## Offline setup in PowerShell 7

Use the existing checkout below or substitute your own path to this branch.

```powershell
Set-Location "$HOME\.codex\worktrees\gemini\AskSarn"
git branch --show-current
# Expect experiment/one-provider
py -3.12 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements-test.txt
& $py -B -m pytest -p no:cacheprovider -q
& $py -B -m scripts.check_demo
& $py -X utf8 -m evaluation.gemini_run
```

Dry run verifies input hashes and all 60 ranked lists against saved PR4.7 D,
including page text, scores and ordering. A fresh run plans 60 calls and sends zero.
No key is needed. Existing journals also get an offline review refresh.

## Optional manual live check outside the frozen experiment

Check project access, current quota, billing and Google's data terms first.
[Gemini 3.5 Flash-Lite](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite)
is a stable text-capable Flash option listed for free-tier experimentation.
Account eligibility and actual charges can vary. We use Google's
[generateContent REST API](https://ai.google.dev/api/generate-content)
with [structured JSON](https://ai.google.dev/gemini-api/docs/structured-output).
This keeps the existing dependencies. Model defaults can change.

Use a process environment variable. The web server does **not** load .env automatically. Only the live evaluation CLI reads GEMINI_API_KEY and GEMINI_MODEL from .env (or .env/.env), with process variables taking precedence.
.env.example lists names only. Never paste keys into chat, source, flags or reports.

```powershell
if (-not $env:GEMINI_API_KEY) { $env:GEMINI_API_KEY = Read-Host 'Gemini API key' -MaskInput }
$env:GEMINI_MODEL = 'gemini-3.5-flash-lite'
$env:ASKSARN_PRIVATE = '1'
$env:ASKSARN_ANSWER_STRATEGY = 'gemini'
$env:ASKSARN_ALLOW_CLOUD = '1'
& $py -m uvicorn app:app --host 127.0.0.1 --port 8010 --workers 1 --no-proxy-headers --no-access-log
```

1. Open [Private](http://127.0.0.1:8010/private) and upload only
   `evaluation/private_upload_dev/pdf/leave.pdf`.
2. Ask **พนักงานประจำได้พักร้อนปีละกี่วัน** once. Confirm transmission once.
3. Check for 12 working days per year and open the quote on leave.pdf page 1.
   This is the expected evidence. Record any failure and stop.

Stop with Ctrl+C. Restarting clears uploads. To return to local extraction run

```powershell
$env:ASKSARN_ALLOW_CLOUD = '0'
$env:ASKSARN_ANSWER_STRATEGY = 'extractive'
Remove-Item Env:GEMINI_API_KEY -ErrorAction SilentlyContinue
& $py -m uvicorn app:app --host 127.0.0.1 --port 8010 --workers 1 --no-proxy-headers --no-access-log
```

Use `rules` for the original local strategy. The new selector takes precedence over
legacy ASKSARN_ANSWER. Cloud requires the new selector, opt-in flag, key and
per-question consent. Render is excluded. Cancel keeps search local.

## Evidence and limits

The backend sends grounded-v1 instructions, a schema, the question and anonymous
IDs with up to three original pages from the selected file (positive trigram overlap,
minimum score 0). Text may cover a whole short document and contain identifying
details. No binary PDF, separate filename, session URL, gold or other file is sent.
Google may retain or use transmitted content. Local deletion cannot retract it.

The server requires strict fields, known IDs and literal nonempty spans for an
answer. It builds links from the owned revision and original page numbers and
checks ownership again before returning. Inspect cloud.evidence for all citations.
The legacy fields show only the first. Verify meaning, conditions, omissions and
possible misleading instructions manually. Related search hits are separate.

No candidates or a valid abstention yields no_evidence. Missing consent/config,
transport failures, invalid responses and bad citations are errors. HTTP 429 can
be ambiguous unless daily quota details are present. There is a 30-second socket
timeout per operation, a response size limit, no interactive retry and no fallback.
A failed or interrupted request might still count against quota.

## Resuming the synthetic evaluation

See the [Phase 5 comparison](evaluation/phase5_results/README.md) first. Rebuild the published tables offline with `python -m evaluation.phase5`. The live switch grants consent for synthetic cases only. Check free-tier access first. Use one process and the original ignored journal. A fresh checkout has **no** journal and would repeat calls. Do not start another primary run.

```powershell
# Original worktree only, after quota is available again
if (!(Test-Path evaluation/runs/gemini/config.json)) { throw 'Missing original journal' }
$env:ASKSARN_ALLOW_CLOUD = '1'
$env:ASKSARN_ANSWER_STRATEGY = 'gemini'
$env:GEMINI_MODEL = 'gemini-3.5-flash-lite'
& $py -X utf8 -m evaluation.gemini_run --live-synthetic --max-requests 60
```

Repeat only within an approved budget. The ignored evaluation/runs/gemini journal
pins commit, hashes, model, prompt and generation settings. It reserves each attempt before sending and skips valid predictions, uncertain calls and permanent errors. Only transient HTTP responses are retryable. It waits at least 13 seconds between requests, respects Retry-After and pauses for long waits, daily quota or repeated failures. Resume only after quota resets. The journal caps attempts at 65 including reservations. Resume checks source hashes and configuration while retaining the initial commit across report-only edits.
Inspect uncertain records manually. Counts cover recorded attempts only.
Missing usage is unknown. Never delete a reservation to retry blindly.

Each prediction includes diagnostics and any parsed proposal. Temporary local
links expire after cleanup. Use filename and page to review the synthetic PDF.
In review.csv compare the answer and citations with gold and D. Set human_verdict
to correct or incorrect for answers on answerable cases after checking every fact.
Import as text without evaluating formulas. Run dry mode again to refresh summary.json.
Errors, pending and missing cases stay separate. Provider timing covers the REST
call. Pipeline timing covers the in-process private question request through
validation and related search, excluding upload, browser and network to the app.
Report sample sizes with p50/p95. These are development comparisons only.
