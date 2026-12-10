# Reproducing the Phase 5 comparison

From the repository root, install requirements-test.txt on Python 3.12 and run
`python -X utf8 -m evaluation.phase5`. This rebuilds the tables offline. No
credential, live request or private journal is needed. Use a scratch checkout
when editing judgments. Keep the first predictions intact.

## Frozen inputs and outputs

The [snapshot](snapshot.json) records application revision
`c1feb72d2b75ae7f9d6d6379f3c909c71e8a1b35`, input and source hashes, prompt,
generation schema, model and attempt diagnostics. The initial smoke D1-01 counts
once. The CLI used the private TestClient route, uploading one synthetic PDF,
asking with explicit consent and deleting the temporary copy. Each request
rechecked the document and candidates before transmission. Session URLs were
checked against the original PDF revision and page, then omitted from publication.

All 60 candidate lists matched [D](../selection_results/runs.json) in order,
text, score, filename and page. Retrieval uses positive character-trigram overlap
and the first three ranked pages. Only the question and anonymous page texts go
into the model's user input. The scoring key stays local. The prompt, model,
retrieval and validation did not change during the run. Generation uses provider
defaults beyond the recorded settings. Future generations may vary.

After D3-07 the existing review CSV exposed a one-pass iterator bug. The fix
materializes rows before checking duplicates. It affects reading saved results.
The journal resumed at D3-08 and retained the rejection. No earlier question
was regenerated. The ignored journal is needed only to continue generation.
See [resume instructions](../../GEMINI.md). The original export command was
`python -X utf8 -m evaluation.phase5 --export evaluation/runs/gemini`.

## Reading the evidence

- [Historical A–D](../selection_results/README.md) retains its original decisions.
  C and D each have outstanding reviews. Never silently promote either upper bound.
- [Matched comparison](matched.csv) uses the same attempted IDs across all arms.
  The secondary delivered slice excludes E errors and can overstate quality.
  Use attempted results for the decision.
- [E slices](metrics.csv) break down document and question type. Errors score zero
  and stay in attempted denominators. They are neither abstentions nor answers.
  Coverage counts delivered answers. Precision uses only delivered answers.
- [Paired changes](paired.csv) compares the final D and E outcomes and includes
  E's automatic decision. [Approved verdicts](approved.csv) records the owner-approved
  AI-assisted decisions for pending C, D and E rows. The historical review CSV and
  raw predictions retain the original verdicts and outputs. The
  [review queue](pending.csv) has no outstanding judgments.
- A positive auto-confirmation requires the normalized final answer to equal
  the full reference and the verified quotes to contain all labeled spans on
  their pages. D applied its exact test to its extractive answer. Quote checks
  themselves remain literal. Correct abstention is automatic on negative labels.
  Bounds assign unresolved judgments zero or one. They are not confidence intervals.
- [Judgments](judgments.csv) contains AI suggestions and reasons. Its human column
  is blank until an actual reviewer signs off. Enter correct or incorrect there
  for pending E rows and rebuild. A human decision takes precedence over a
  suggestion. Preserve actors, scope, negation, units, timing and exceptions.
  A genuine quote alone cannot establish semantic support.

## Timing and price

[Performance](performance.json) uses nearest-rank p50 and p95 per attempt.
Provider time includes network and response reading. Pipeline time covers the
in-process question POST including retrieval, provider, validation and related
search. It excludes upload, startup, deliberate pacing and browser latency.
A–D are earlier local measurements with different instrumentation.

[Google standard text pricing](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite),
checked 11 December 2026 Bangkok time, lists USD 0.30 per million input tokens,
0.03 for cached input and 2.50 for output including thinking. No tools or explicit
cache were requested. Missing optional breakdowns are unknown. Check the total
against reported categories before estimating. Operating estimates include
rejected generations and divide by delivered questions. The successful-only
subtotal excludes failed attempts. Missing usage makes an all-attempt estimate
unknown. These projections assume the same workload and exclude hosting and tax.
The owner confirmed free-tier status. No billing statement was available.
