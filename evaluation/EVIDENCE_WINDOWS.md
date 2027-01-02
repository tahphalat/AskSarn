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
internal boundary. Omit it instead of inventing a row or cutting a qualifier.
If nothing safe remains, abstain before transport. Treat clipped evidence as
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
