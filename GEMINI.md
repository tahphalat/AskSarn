# Gemini answer modes

The public demo stays rule-based by default. Only the private loopback route supports Gemini unless the separate public-sample switch is explicitly enabled. That public mode is still limited to the two bundled sample PDFs and is documented below. Use synthetic data only. The default is offline. See the [live development report](evaluation/phase5_results/README.md) separately from mocked tests.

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

## Public sample mode (default off)

This is a separate opt-in from the private route. It never accepts uploads and only
serves the bundled `travel` and `training` PDFs through `POST /ask` with an explicit
`scope`. Leave `ASKSARN_PRIVATE` at `0`. The server does not read `.env`, so set
process environment variables and restart:

```powershell
$env:ASKSARN_PUBLIC_GEMINI = '1'
$env:ASKSARN_ALLOW_CLOUD = '1'
$env:GEMINI_API_KEY = Read-Host 'Gemini API key' -MaskInput
$env:GEMINI_MODEL = 'gemini-3.5-flash-lite'
$env:ASKSARN_PUBLIC_GEMINI_TIMEOUT = '12'
$env:ASKSARN_PUBLIC_GEMINI_RPM = '6'
$env:ASKSARN_PUBLIC_GEMINI_CONCURRENCY = '2'
$env:ASKSARN_PUBLIC_GEMINI_MAX_CALLS = '200'
```

`GET /config` returns `{"public_gemini":true}` only when the switch, cloud allow flag,
valid model name and key are all present. The page then shows an AI label and a notice
that the question and related sample-PDF text go to Google. Retrieval always runs
against the selected sample document first; if no candidate page is found, the model
is not called and the response is `no_evidence`. If the provider fails, times out, or
returns an answer/citation that fails validation, the route returns HTTP 503 without
provider details. The legacy rule path is unchanged when the switch is off.

Requests accept up to 300 question characters and 4 KiB of JSON. The provider
receives at most three selected-document pages by default, each capped at 4,000 characters,
in a single generation request with a bounded socket timeout. Limits are
in-memory per process: per-client RPM, global concurrency and a total call budget
(`ASKSARN_PUBLIC_GEMINI_MAX_CALLS`). They reset on restart and are independent
across workers and instances. The limiter keys on the ASGI client address and
depends on Uvicorn's trusted-proxy configuration for separate clients behind a
proxy. Verify the proxy trust boundary before setting `FORWARDED_ALLOW_IPS` to
specific ingress addresses. A shared proxy address means a shared client limit.
Keep access logging off and omit questions, excerpts and keys from diagnostics.

`ASKSARN_PUBLIC_GEMINI_FULL_DOCUMENT=1` enables the experimental context
strategy for scoped public Gemini requests. A document qualifies when all
physical pages are readable, each has at most 4,000 characters, and the source
text totals at most 12,000 characters. The context starts with up to seven
positive-ranked pages and appends the remaining pages in physical order. An
eligible document with no positive overlap uses physical order throughout.
Other documents use the normal top-three path. Citation verification still
checks the exact text sent for each candidate ID.

`ASKSARN_PUBLIC_GEMINI_SPAN_IDS=1` separately enables span-cited grounded
answers for scoped public Gemini requests. The selected context is split into
contiguous source spans with unique sequential IDs and the request carries a
document-revision scope. Spans cover exact source slices; table pages with unit
headers stay whole within the span limit, and no span crosses the public
character limits. Contents pages remain eligible when the question asks what
the document lists. The model returns a natural Thai answer, the document
scope, and groups of span IDs supporting each factual claim. AskSarn rejects a
mismatched scope, unknown IDs, duplicate IDs within a claim, or an empty
answer/claim set when answered. It resolves accepted IDs against the current
context and returns their exact excerpts and page citations without replacing
the model's natural answer. A valid-scope no_evidence response with no claims
is reduced to the standard empty abstention; explanatory answer text is
discarded rather than returned. A compound claim may cite spans from more than
one page and each span keeps its own page citation.

`ASKSARN_PUBLIC_GEMINI_CLAIM_VERIFICATION=1` separately enables the opt-in
verified-claims experiment (`grounded-claim-verification-v1`). It implies span
context and works even when `ASKSARN_PUBLIC_GEMINI_SPAN_IDS=0`. The first model
call returns an ordered list of at most 8 atomic claims, each with at most 1,000
characters and only IDs from its own supporting spans. AskSarn resolves those IDs
locally against the current document scope before any verification. Each claim
is then checked by a separate provider request that receives only the question,
that claim, and its cited spans, with no final answer and no sibling claims. Only an
exact JSON verdict of `SUPPORTED` passes strict schema validation. A validated
answer is assembled deterministically in claim order from the listed claims and
their exact spans. An explicit `INSUFFICIENT` or `INCOMPLETE` verdict discards
all claims and returns the standard empty abstention. A verifier timeout, HTTP
error, malformed JSON, extra field, wrong-case or unknown verdict, or non-`STOP`
finish never exposes a generated claim: the response falls back to exact source
excerpts prefixed with `ข้อความจากเอกสาร:` and each cited page. Invalid
generator scope, IDs, empty claims, or bounds return the existing HTTP 503 error
path. Claim mode can make up to 9 provider requests for one public question (1
generator + up to 8 verifiers); the public limiter still counts one user request,
so review the cost cap before any live trial. All three experimental flags default
to off; span and full-document flags remain independent of claim verification.

For Render, keep `ASKSARN_PUBLIC_GEMINI=0`, `ASKSARN_ALLOW_CLOUD=0`,
`ASKSARN_ANSWER_STRATEGY=rules` and `ASKSARN_PRIVATE=0` by default. For a controlled
trial, use one worker and one instance, set the public variables shown above in
the service's Environment settings, store `GEMINI_API_KEY` as a backend secret,
and restart with the new environment. Verify `/health`, then `/config` and the
browser notice. Before unrestricted activation, verify an enforced Gemini API
Project Spend Cap for a dedicated Google AI Studio project, or an enforceable
provider quota at an acceptable level. A regular billing alert is informational.
[Google's Gemini API Project Spend Caps](https://blog.google/innovation-and-ai/technology/developers-tools/more-control-over-gemini-api-costs/).

To roll back, set `ASKSARN_PUBLIC_GEMINI=0`, restart and confirm `/config` reports
`false`. Set `ASKSARN_ALLOW_CLOUD=0` to disable the cloud opt-in and remove the
public key if it is no longer needed. If the revision itself is unhealthy,
redeploy the previous known-good revision using the standard Render rollback.

Run `python -m scripts.check_public_gemini` for the offline development smoke.
With the process environment above and explicit approval for one provider call,
run `python -m scripts.check_public_gemini --live`. Review the printed answer
against the expected quote and conditions. See [the development QA report](PUBLIC_DEMO_QA.md).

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
