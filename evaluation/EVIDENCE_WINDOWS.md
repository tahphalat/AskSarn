# Evidence windows experiment

## Design before implementation

Keep `ASKSARN_PUBLIC_GEMINI_EVIDENCE_WINDOWS` off unless exactly `1`. Only
public ranked QA with positively matched, clipped pages is eligible. Preserve
existing ranking, per-page allocations including partial last pages at ranks
5/7, total 12,000 characters, physical page numbers and invocation limits.
Leave full-document hits, zero-hit sampling, claim verification and private QA
alone. Do not change short pages, PDF extraction, provider settings or storage.

Use query trigrams to find relevant blocks of whole source lines within each
selected original page. Prefer nearby context, retain an opening excerpt when
possible, and allow multiple separate ranges for distant answers. Merge
overlap. A single line longer than the allowance has no guaranteed safe
internal boundary. Do not create a new window inside such a line.
If no window fits, keep the original hit and its existing validator. Treat clipped evidence as
partial and explicitly caution the model against claims of exhaustive coverage.

Each supplied excerpt has an independent candidate ID. Keep the original
filename, physical page and character offsets for audit. Only exact contiguous
source substrings may enter a candidate. Validate quotes against that candidate
alone, and allow the existing Span ID path to subdivide each separately.
No stitching, synthetic separators, cross-document lookup or extra generation.
The method cannot infer missing table headers, distant exceptions or semantics.

## Development gate

Use new Thai and English controls with late complete rows, split procedures,
multi-part queries, close numeric boundaries, overlapping matches, original
whitespace and Unicode. Check both public API paths, quote and span validation,
IDs, caps, negative and hostile cases. Compare off/on at rank 3 with the
unchanged multilingual development fixtures from 53b32e9 and existing Thai
sample cases. Count complete questions and exact evidence separately from
selected pages. Show misses outside selected pages and indivisible lines.
Require recovery of every selected late control with a usable lexical anchor
and complete lines that fit, no loss of previously covered direct or
same-language controls, no extra calls, no enlarged page budgets or citation
leaks. Freeze before fresh independent evaluation. No provider or blind data.

## Frozen selection policy

A selected page gets its original prefix allowance, never more than 4,000
code points. The whole request retains the 12,000-character source budget.
For clipped pages, group consecutive whole lines up to a target of
`min(320, max(64, allowance))` characters, leaving larger lines separate.
Use the retriever's NFC, case-folded, whitespace-free trigrams. Choose up to
three anchors in order of most new shared trigrams, then total shared trigrams,
then earliest occurrence. Try the preceding and following block at each step.
Fill remaining space from the opening blocks. Coalesce overlap or intervening
whitespace of up to two characters, including CRLF. Emit at most four disjoint
slices in source order. A match beyond the chosen pages cannot be recovered.

A post-implementation stress probe caught a loss of early evidence when an
entire page occupied one overlong line. The final policy keeps the existing
hit when no whole-line range fits and records `prefix_fallback` in audit
offsets. This avoids a new abstention on early lookups. It cannot recover
a late fact in that line. The original prefix can still end mid-condition,
so the partial-context prompt warns against incomplete edge values.
Span mode retains its existing pre-provider abstention if no span would
have been sent. The upload discovery fallback explicitly opts out.

## Development results

Four fresh processes used mocked transport, rank three, full-document and
claim verification off. Both quote and Span ID modes produced these coverage
counts. Each gold excerpt had to occur in one transmitted piece on the
correct physical page. A question passed only if all its excerpts did.

| Development set | Complete off → on | Exact excerpts off → on |
| --- | ---: | ---: |
| New controls | 1 → 7 of 7 | 2 → 9 of 9 |
| Existing Thai sample PDFs | 9 → 9 of 12 | 15 → 15 of 19 |
| Previous diagnostic uploads | 4 → 4 of 7 | 8 → 8 of 11 |
| Multilingual development | 22 → 24 of 40 | 33 → 35 of 58 |
| Total | 36 → 44 of 66 | 58 → 67 of 97 |

| Mode | Source characters across 76 cases | Calls | Median / p95 ms | Peak MiB |
| --- | ---: | ---: | ---: | ---: |
| Quote off | 192,262 | 76 | 1.84 / 3.02 | 54.96 |
| Quote on | 190,636 | 76 | 2.19 / 3.59 | 54.97 |
| Span off | 187,503 | 75 | 2.66 / 4.02 | 54.97 |
| Span on | 186,280 | 75 | 2.17 / 5.75 | 54.84 |

One pass per variant on a shared Linux machine, with the regression suite
running concurrently. Timings measure local `gemini.ask` including the mock,
and peak RSS includes imports and fixture ingestion. Source counts exclude
instructions, identifiers and JSON. Additional candidates and the caveat can
increase serialized bytes even if fewer source characters are sent.

All eight eligible late controls gained complete evidence. No previously
present gold excerpt disappeared. The 21 cases still missing at least one
required page were JC-04, CM-04, FR-04, strict, budget, island-1-en,
island-2-en, island-4-en, island-5-en, orchard-2-th, orchard-3-th,
orchard-4-th, orchard-4-en, orchard-5-th, loom-1-en, loom-2-en, loom-4-th,
loom-4-en, sky-2-th, sky-4-th and sky-5-th. The separate clipped case
remained unresolved on a single line longer than the budget. Its Span ID
request abstained before transport in both arms. The ten negative controls
exercise transport only. Echoed citations test binding, never entailment
or actual abstention quality.

## Reproduction and next gate

Run the following from the worktree root with test requirements installed.
The optional pinned fixture files come from the previous local development
worktrees. Omitting both leaves the new controls and Thai samples.

```sh
python -B -m evaluation.window_study --windows \
  --diagnostic ../rag-eval/evaluation/qa_diagnostic.py \
  --multilingual ../me5-dev/evaluation/multilingual_dev/fixtures.py \
  --out /tmp/windows-new.json
```

Omit `--windows` for baseline. Add `--span` to either configuration for
Span IDs. Use a fresh output path each time. For the independent study,
freeze the selected documents, physical pages and questions before exposing
labels. Compare exact payload pieces under both settings. Separate selection,
truncation and generation errors. Check early lookups, missing conditions,
tables, long single lines, and cases with competing repeated headings.
Keep the feature off pending independent review. A later translation study
could compare zero-hit sampling against one consented question-only
translation and local reranking within the same document revision. It would
require a separate provider budget, failure policy and privacy review.
