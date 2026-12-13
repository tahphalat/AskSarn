# PR6 frozen D versus Gemini results

Application revision a4b4706e784aedeb6ca276a7ff7efef3f84f0da7.
The first run attempted all 12 questions against the same ranked candidates and
explicit document scope. Saved outputs were scored offline against the external
key and original PDF text. The positive judgments are AI-assisted.
No unresolved judgments remain. The lower and upper bounds coincide.

| Metric | Extractive D | Gemini 3.5 Flash-Lite |
|---|---:|---:|
| Overall correctness | 5/12 (41.7%) | 11/12 (91.7%) |
| Complete answerable correctness | 0/7 (0%) | 6/7 (85.7%) |
| Correct abstention | 5/5 (100%) | 5/5 (100%) |
| Complete semantic support among answers | No answers | 6/6 (100%) |
| Literal provenance among emitted spans | No spans | 7/7 (100%) |
| Wrong-document citations | 0 | 0 |
| Unsupported answers | 0/5 (0%) | 0/5 (0%) |
| False abstentions on positives | 7/7 (100%) | 0/7 (0%) |
| Provider errors | 0 | 1/12 (8.3%) |
| Citation validation errors | 0 | 0 |
| Answer latency p50 / p95, ms | 0.84 / 1.27 | 860.62 / 1552.42 |

Gemini issued 12 generation requests and made no retries. Provider latency was
859.88 / 1551.58 ms p50 / p95 across 12 attempts. One answerable case returned
HTTP 503 despite the required page being among the candidates. It received zero
credit and was retained as an error. No quota pause occurred. The two-fact
answer included both the key pickup location and the return instruction, with
two verbatim spans on the correct page. All delivered positive answers had
valid citations covering the requested facts. D abstained on all 12 cases.

Keep Gemini opt-in for local synthetic experiments and retain the current public
strategy. On this small previously seen set, Gemini substantially improved
answer coverage. Five negative cases and one provider failure leave open
questions about reliability and unsupported answers on other documents.
Use fresh policy documents before making a release decision.

See [protocol and commands](FROZEN_RELEASE.md). Focused evaluator, Gemini and
extractive tests passed (30 tests, one existing TestClient deprecation warning).
