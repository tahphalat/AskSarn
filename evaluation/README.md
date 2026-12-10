# Private upload development evaluation · AskSarn-Selectable v1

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

## Official PR4 development findings

The accepted run used application revision 20bb931 on six Selectable PDFs. The recorded times belong to that run. The dataset name was corrected during finalization. SHA-256 hashes identify the exact PDFs, questions and key. Use only this version for the development comparison.

All 34 pages and 51 labeled spans were searchable. Official Hit@1 and Hit@3 both reached 10/42. Nine questions had complete support, one had partial support and 32 missed. All 60 final decisions abstained, tying always-abstain at 18/60. No citation accuracy can be estimated. Neither travel rule recognizes these questions. Both leave probes abstain even though the longer wording retrieves page 2.

The separate pre_threshold_replay recomputes rankings from saved searchable pages using the checked-out trigram implementation at zero cutoff (zero overlaps are still excluded). It is diagnostic only. Keep the retrieval revision fixed when rescoring. Official metrics use the recorded post-threshold list, which may be shorter than k. Complete coverage requires every labeled span across the selected pages. No synthetic padding or fallback answers are used.

Prioritize retrieval diagnostics on paraphrases and multi-fact coverage. Even perfect retrieval would leave the current answer rules outside their supported question types. Compare future answerers on identical candidates and track unsupported answers separately.

See [PR4.6 retrieval calibration](calibration/README.md) for the separate threshold experiment.
