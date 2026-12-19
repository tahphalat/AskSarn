# Phase 2.1 offline handoff

Phase 1 base: `fd7bb2bcf65573282048fd5cf0e0d35adca4d2f8`. The frozen
15-question development set (12 answerable and 3 unanswerable) and original
PDF SHA-256 values were verified. Windows CRLF checkout of the JSON is
verified using canonical LF bytes. No frozen artifacts were rewritten.
The historical live strict score of 7/15 remains historical.

## Context selection

Public Gemini ranks positive character-trigram cosine overlap within the
selected document. The default remains three pages. Set
`ASKSARN_PUBLIC_CONTEXT_PAGES=5` or `7` to opt into extra ranked pages,
with the original first three retained, at most 4,000 characters per page and
12,000 total. Invalid or absent settings use three. Private candidate
selection, offline search and public rate limits are unchanged.
No additional provider requests are made.

## Citation verification

Exact matches are checked first. A fallback compares contiguous normalized
substrings, retaining source offsets and returning the original substring.
It folds CRLF to LF, collapses runs of ASCII spaces between letters, applies
NFC to letter-plus-combining-mark clusters, and removes an isolated line break
inside a Thai combining-mark sequence. Ordinary newlines, tabs, numeric
spacing, punctuation and all substantive characters remain significant.
Fallback matches with multiple positions or partial normalized clusters are
rejected. Exact matches retain prior behavior. Candidate boundaries are fixed
by the actual transmitted payload, including truncation. Source page and
revision attribution continue through existing routes.

PDF extraction can lose table structure, so consecutive words across cells
may be ambiguous even when contiguous. No row rearrangement or whitespace
removal across ordinary line breaks is permitted. Some legitimate PDF wrapping
will still be rejected. A verified quotation establishes text provenance
only. It cannot establish semantic entailment, answer completeness, or
proper abstention.

## Offline development results

Actual transport is mocked and payloads captured. See
[rag_reliability_results.json](rag_reliability_results.json) for each question,
candidate page and character count, span membership, changes and timings.

| Metric | 3 pages (A) | 5 pages | 7 pages (B) |
| --- | ---: | ---: | ---: |
| Top-1 evidence hit | 9/12 | 9/12 | 9/12 |
| Hit@3 | 12/12 | 12/12 | 12/12 |
| Recall@3 macro | 88.89% | 88.89% | 88.89% |
| All evidence in top 3 | 9/12 | 9/12 | 9/12 |
| All evidence in actual context | 9/12 | 11/12 | 12/12 |
| Required spans in context | 15/19 | 18/19 | 19/19 |
| Scope isolated | 15/15 | 15/15 | 15/15 |
| Total context characters | 36,409 | 63,999 | 89,764 |
| Max per question | 3,034 | 4,868 | 6,781 |
| Mocked / real calls | 15/0 | 15/0 | 15/0 |

Gains for five pages: JC-04 span 1 (page 3), FR-04 spans 3 and 4
(page 8). Seven pages also gains CM-04 span 3 (page 7). No spans lost;
the remaining 12 questions have unchanged span coverage. The failure
cause was the candidate cutoff at three pages, rather than extraction or
truncation. Expansion increases context volume and may increase distraction
or token cost. The 7-page strategy stays opt-in until live evaluation and
an independent holdout are available.

The recorded retrieval p50/p95 in milliseconds for 3, 5 and 7 pages
were 1.9388/2.3868, 2.0167/2.7927 and 1.9685/2.4615 respectively.
Preparation-to-mock p50/p95 were 2.6634/5.3724, 2.905/3.4628 and
2.7753/3.341. These are single-run local timings, not provider latency.

## Regression status

Baseline pytest: 155 passed. Phase 2: 186 passed (31 new), including
normalized citations, adversarial cases, payload boundaries and context
budgets. One existing Starlette deprecation warning. Demo smoke 30/30,
multi-domain 3/3, mocked Gemini 10/10, local FastAPI release passed, and
legacy evaluation validation passed 60 cases with no warnings. Actual
Gemini calls: zero. No Docker image verification was possible.

## Reproduce offline

From repository root in PowerShell:

```powershell
$env:ASKSARN_ALLOW_CLOUD = "0"
$env:ASKSARN_PUBLIC_GEMINI = "0"
$env:ASKSARN_PUBLIC_CONTEXT_PAGES = "3"
$env:GEMINI_API_KEY = "offline-placeholder"
.\.venv\Scripts\python.exe -X utf8 -c "import pytest, gemini; from unittest.mock import patch; p=patch.object(gemini,'HTTPSConnection',side_effect=AssertionError('Network disabled')); p.start(); raise SystemExit(pytest.main(['-q','-p','no:cacheprovider']))"
.\.venv\Scripts\python.exe -X utf8 -m scripts.check_demo
.\.venv\Scripts\python.exe -X utf8 -m scripts.check_public_gemini
.\.venv\Scripts\python.exe -X utf8 -m evaluation.run validate
.\.venv\Scripts\python.exe -X utf8 -m evaluation.rag_reliability --out evaluation/runs/rag-reliability-repeat.json
```

Use a fresh output filename. The runner captures the actual payload with a
mock and blocks HTTPS. The local release smoke uses a separate terminal
running `python -X utf8 -m uvicorn app:app --host 127.0.0.1 --port 19376`
with cloud flags off, then `python -X utf8 -m scripts.check_release http://127.0.0.1:19376`.
Docker CLI was installed but its daemon was unavailable.

## Future live protocol (requires separate authorization)

Do not execute these commands until authorized. Load the real Gemini key
from a secret store into the shell. Use the same model, frozen cases,
timeout, prompt and verifier across both context variants to isolate
context selection. The existing live runner waits at least 11 seconds
between calls, caps each variant at 15 (30 total), and stops on specified
quota/access errors. Output directories must be fresh. Do not rerun failures
without additional authorization.

```powershell
$env:ASKSARN_ALLOW_CLOUD = "1"
$env:ASKSARN_PUBLIC_GEMINI = "1"
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
$env:ASKSARN_PUBLIC_GEMINI_TIMEOUT = "12"
foreach ($pages in @("3", "7")) {
    $env:ASKSARN_PUBLIC_CONTEXT_PAGES = $pages
    .\.venv\Scripts\python.exe -X utf8 -c "import os; from pathlib import Path; from evaluation.rag_reliability import frozen_cases; from evaluation.multidomain_mini_v1 import run; from hashlib import sha256; cases=frozen_cases(); docs,_=run.ingest(cases); n=os.environ['ASKSARN_PUBLIC_CONTEXT_PAGES']; digest=sha256((run.DATA/'manifest.sha256').read_bytes().replace(b'\r\n', b'\n')).hexdigest(); config=run.configuration(digest); config.update(retrieval='ranked top '+n, context='max 4000/page and 12000 total'); run.live_run(Path('evaluation/runs/rag-live-'+n), cases, docs, config, 15)"
    if ($LASTEXITCODE -ne 0) { break }
}
$env:ASKSARN_ALLOW_CLOUD = "0"
$env:ASKSARN_PUBLIC_GEMINI = "0"
$env:ASKSARN_PUBLIC_CONTEXT_PAGES = "3"
```

Review all required facts and citations manually against source PDFs, and
score strict correctness, partial answers, abstention, errors, token usage
and latency separately. Both future variants use the improved verifier;
compare the original Phase 1 historical strict result separately. The
development-set coverage improvement does not establish generalization.
