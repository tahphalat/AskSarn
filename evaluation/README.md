# Private upload development evaluation v1

[Saved PR4 results](baseline/report.md) · [Case ledger](baseline/cases.csv) · [Metrics](baseline/metrics.json)

Run from the repository root in Windows PowerShell. Use a new output directory per prediction run. Only evaluate the bundled synthetic set. Reports intentionally retain questions, page text and quotes. Never use private uploads here.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
$py = ".\.venv\Scripts\python.exe"
& $py -X utf8 -m evaluation.run all --out evaluation/runs/pr4
& $py -X utf8 -m evaluation.diagnose --out evaluation/runs/pr4
```

Alternatively run validate, predict and score separately in that order. Validation uses labels solely to check IDs, raw evidence, physical pages and distributions. It reports extraction warnings without repairing labels. Prediction reads only questions.json (ID, document, question) and PDFs. Each file gets a fresh loopback TestClient session, one real upload, scoped requests and deletion. Failed uploads produce an error row for every affected question. No external model or server is required.

The observer wraps answer.retrieve in this serial process, records the original ranked list and returns it unchanged. Do not run it concurrently in a serving process. The normal endpoint also performs a related search. Tests compare unobserved and observed outputs. Saved private links expire on cleanup. Verify offline using the saved document, hash, page and original text.

## Scoring and review

- All 60 count toward correctness. Correct means a complete cited answer or a clean abstention on an unanswerable question. Errors score zero. Lower bound counts confirmed cases, upper adds pending. An empty denominator means undefined.
- Ingestion counts successful uploads and searchable physical pages. Available counts labeled quote spans in those records. Raw extraction is reported separately by diagnose. One span is one key entry, not necessarily one semantic fact.
- On answerable questions, page_hit counts any labeled document/page in the first k candidates. all_pages requires every labeled page. hit additionally requires at least one matching span at its labeled location. complete requires every span, including distinct statements on the same page. spans is micro coverage. Missing predictions contribute zero. Top three describes the displayed cutoff. The rule answerer can inspect lower ranks.
- Normalize NFC, Thai digits and repeated whitespace for evidence comparisons. Keep words, units, conditions and negation. Span containment is a retrieval proxy. Citation provenance requires the original verbatim quote, matching filename, actual indexed page and matching session PDF revision link. Complete cited coverage requires all labeled spans in that citation.
- Auto-confirm a positive only for normalized full reference equality with provenance and complete evidence. A different valid quote goes to review, including alternative evidence. Invalid citations fail. Human reviewers must check every fact, conditions, polarity, units and cited support. Current single-quote schema cannot cite multiple pages. No LLM judge.
- False abstention counts answerable abstentions over all answerable. Abstention precision counts justified abstentions over all abstentions. Recall uses all unanswerable. Unsupported here means an answer on a gold-unanswerable case, reported per unanswerable and per emitted answer. Incorrect responses on answerable cases require separate examination.
- Primary categories identify the earliest observed gap against the key. Secondary records downstream problems. A retrieval gap alone cannot establish why the rule abstained. Ingestion failures block downstream measurement.
- Times are milliseconds, nearest-rank percentiles. Upload includes local file read and worker startup. Request includes TestClient dispatch, both application searches, answer and serialization, excluding startup, ingestion, network, reviewer time and the two probes. Retrieval times only the first ranking call. Counts show actual timed samples.

Edit only pending rows in review.csv. Enter correct or incorrect in decision and explain in notes. Leave unresolved decisions blank. Save UTF-8 CSV. Recompute without inference:

```powershell
& $py -X utf8 -m evaluation.run score --out evaluation/runs/pr4
```

To review the saved run copy baseline into a separate output directory first. Keep IDs, inputs and labels fixed. Future variants should emit the same prediction contract, record model/settings and compare paired cases under the same retrieval, scope, review and timing protocol. Use a fresh document-level holdout for final claims. These six synthetic policies and repeated questions are small, correlated and already inspected. They cannot estimate real-world performance reliably.

## PR4 findings

The raw reader found all 51 spans. Every handbook page contains a NUL in the title. The existing catalog rejects such pages, leaving no records and HTTP 422 for the entire upload. Ten cases therefore lack predictions. No labels were changed. Of 35 searchable answerable cases, 21 miss the evidence at three and 14 retrieve complete support but abstain. The two travel-only question patterns recognize none of the 60 questions. All 15 successes are justified abstentions. No semantic review is pending because no positive answer was emitted.

Both extra sick-leave questions refer to leave.pdf page 2, which specifies three consecutive working days and attachment on return. The shorter question scores 0.2286, below 0.25. The longer scores 0.5994 and surfaces the page as related evidence. Neither enters an answer rule. The reported positive answer for the longer wording was not reproduced. The probes are excluded from metrics.

Prioritize retrieval diagnostics on paraphrases with the answer layer frozen. Track complete coverage, especially multi-fact, and preserve document isolation. Separately investigate the handbook extraction rejection. A later answer-selection comparison should measure gains on identical candidates and monitor unsupported responses. Higher retrieval alone cannot expand the current answer rules.
