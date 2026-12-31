# AskSarn contiguous evidence IDs · paired live trial

## Implementation

`ASKSARN_PUBLIC_GEMINI_SPAN_IDS=1` enables the opt-in public span-ID path. Gemini receives contiguous source spans from the context selected by the existing engine. Each span has an ID scoped to the document and revision. Under `grounded-spans-v5`, the model returns a natural Thai answer plus groups of supporting span IDs. The server resolves those IDs against the transmitted set, returns the exact source excerpts with existing page citations, and preserves the model's natural answer. Unknown IDs, IDs from outside the transmitted context, duplicate IDs within a claim, and malformed answered/abstention payloads are rejected.

The answer and citation objects use the existing public API contract. The model can paraphrase grounded facts rather than being limited to copied excerpts, while every delivered citation remains an exact source slice. Contents and table pages remain available as evidence spans; table pages with unit headers stay whole within the span limit. Span selection can still be incomplete or irrelevant, so independent review grades whether the natural answer and chosen spans support the question. The span-ID and full-document flags both default to off. The ranked fallback and per-page and aggregate source character limits remain in effect.

## Method

The [runner](span_live.py) compared the Phase 1.2 full-document verbatim-quote approach with the span-ID approach on the same selected pages. Both arms used `gemini-3.5-flash-lite`, a 12-second timeout, bounded full-document context and the same document revisions. The quote arm used `grounded-v1`. The span-ID arm used `grounded-spans-v5`, its own schema and natural grounded answers with server-resolved span citations.

The [holdout](span_holdout.json) was frozen before testing, with six answerable cases and two abstentions across the three synthetic PDFs. Its SHA-256 is `d07f448577679f81de759bdc2db99f604d8780b75f8e8fff1601bc08dedb67c7`. The chicken-menu question was the triplicate anchor. The trial planned 22 slots across 11 case pairs and ran under a strict cap of 26 requests including retries. It used 24 requests: two transient HTTP 503 responses were retried within their slots and both recovered. Two requests remained unused.

The ignored [run directory](runs/span-live-05/) contains numbered attempt journals, raw response envelopes, context pages, payload hashes, prompt and source hashes, per-request diagnostics, and independent [review rows](runs/span-live-05/review.json). Grounding was checked against the natural answer claim by claim using its cited span text; consistent with the prior review protocol, a table excerpt could use its own page's column headers and units, and an ingredient excerpt could use its own page's recipe title. A title or contents entry alone could not establish an ingredient.

## Live results

| Measure | Quote | Span IDs |
| --- | ---: | ---: |
| Slots completed | 11/11 | 11/11 |
| Requests attempted | 11 | 13 |
| HTTP 200 / HTTP 503 | 11 / 0 | 11 / 2 |
| Delivered answered responses | 7 | 9 |
| Correct abstentions delivered | 2/2 | 1/2 |
| Anchor complete, grounded and cited | 1/3 | 3/3 |
| Holdout answerable complete, grounded and cited | 5/6 | 5/6 |
| All answerable complete, grounded and cited | 6/9 (66.7%) | 8/9 (88.9%) |
| Holdout total strict pass | 7/8 | 6/8 |
| Delivered natural answers supported by cited spans | 6/7 | 9/9 |
| Required facts in delivered answerable responses | 21/21 | 28/29 |
| Citation validator rejections | 2 | 0 |
| Other contract rejections | 0 | 1 |

| HTTP 200 only | Quote | Span IDs |
| --- | ---: | ---: |
| Engine latency p50 / p95 | 3,212 / 6,951 ms | 3,069 / 7,366 ms |
| Provider latency p50 / p95 | 3,207 / 6,943 ms | 3,066 / 7,361 ms |
| Reported input / output tokens | 52,857 / 2,129 | 58,308 / 1,607 |
| Reported total tokens | 54,986 | 59,915 |
| Mean reported total tokens per HTTP 200 | 4,999 | 5,447 |

The span arm used about 9.0% more reported total tokens per successful response and about 10.3% more input tokens, while producing 24.5% fewer output tokens. Median engine latency was 143 ms lower; its p95 was 415 ms higher on 11 successful samples. Across both arms, 22 HTTP 200 responses reported 111,165 input, 3,736 output and 114,901 total tokens.

## Grounding and completeness findings

All nine delivered span-arm answers were supported by their cited spans. In the anchor, each of the five menus was backed by a recipe chunk containing a chicken ingredient; the additionally cited contents chunk was redundant but harmless. The quote anchor in slot 1 named the correct five menus, but its citations were recipe titles only and did not establish chicken use for ramen, curry or chawanmushi, so it failed independent grounding even though the validator accepted every ID. Quote slots 6 and 18 were rejected for non-exact citations (stitched non-contiguous lines and a flattened newline).

Span slot 10 (SP-01) answered only three of four recipes: it omitted the 450 mL frying oil in the pork-cutlet rice bowl recipe on cookbook page 8. Its stated facts were grounded, but the exhaustive enumeration was incomplete. Span slot 18 (SP-06) returned a semantically correct abstention with an explanatory Thai sentence in `answer`; because `status=no_evidence` requires an empty answer and empty claims, the engine rejected it as `invalid_response`.

## Recommendation

**Revise before approving rollout.** Span IDs achieved the anchor target (3/3), all delivered span answers were grounded by their citations, exact citation validation eliminated the quote-arm delivery failures, and the cost increase was modest. However, the 8/9 answerable rate is 88.9%, below the 90% target, because SP-01 missed one recipe; SP-06 also failed the abstention output contract. Keep both experimental flags off by default.

## Post-trial targeted fixes

The SP-01 span response was diagnosed before changing code. Rebuilding the frozen request from the recorded page order and question reproduced payload hash `1a3af21e82895f35fe981e3a9744ca96bf140d25df581981389827acb7d7b27a`. Candidate 4 was cookbook page 8; its span 7 contained `น้ำมันรำข้าวสำหรับทอด 450 มล.` with the recipe title. The evidence was present and transmitted, so the omission occurred during generation rather than context selection or chunking.

`grounded-spans-v6` now instructs the model to scan every supplied span for list questions, treat a requested noun as matching qualified forms with extra use or preparation wording, and never silently drop such an entry. A regression test checks both the prompt instruction and that exact and qualified spans reach the request. Separately, a valid-scope `no_evidence` response with empty claims is now collapsed to the standard empty abstention; explanatory prose is discarded, while claims on an abstention still fail validation.

## Span-ID only retest after fixes

The [retest runner](span_retest.py) ran under an approved cap of 10 API attempts: six frozen unseen holdout cases, the chicken anchor regression, the original SP-01 oil regression, and two transient-error retry reserves. The unseen [holdout](span_retest_holdout.json) was frozen before requests with four answerable cases and two abstentions across the three PDFs; its SHA-256 is `d52040e49463de77224a8bedbc76afb957ed4ce54e5b0432f324cd85323f7d28`. All cases used the span-ID path only with `grounded-spans-v6`, `gemini-3.5-flash-lite`, full-document context, a 12-second timeout and 11-second request spacing. The ignored [run directory](runs/span-retest-01/) contains attempt journals, redacted response envelopes, config hashes and [independent review rows](runs/span-retest-01/review.json).

The run used 8 of 10 attempts: all 8 slots returned HTTP 200, no transient retry was needed, and 2 attempts remained unused.

| Measure | Result |
| --- | ---: |
| Slots completed | 8/8 |
| HTTP 200 / HTTP 503 | 8 / 0 |
| Unseen answerable complete, grounded and cited | 3/4 (75.0%) |
| Unseen correct abstentions | 2/2 |
| Unseen strict pass | 5/6 (83.3%) |
| Chicken anchor complete, grounded and cited | 1/1 |
| Original SP-01 oil regression complete, grounded and cited | 1/1 |
| All answerable complete, grounded and cited | 5/6 (83.3%) |
| Delivered natural answers supported by cited spans | 6/6 |
| Required facts in delivered answerable responses | 22/23 |

The fix generalized to the new qualified enumeration: RT-01 resolved generic `น้ำตาล` to `น้ำตาลทราย` and returned all four recipes with amounts, supported by the recipe chunks. SP-01 returned all four oil entries including the page-8 frying oil (`น้ำมันรำข้าวสำหรับทอด 450 มล.`), and the anchor returned all five chicken menus with recipe-chunk support. Both unseen abstentions returned `no_evidence` with empty answer and evidence; no validator rejections occurred.

One unseen answerable case failed completeness. RT-03 returned the pre-cleaning safety steps correctly and was fully grounded, but for post-frothing care it only mentioned a steam purge conditional on running a full 60 seconds of steam. It omitted the page-6 general requirement to wipe and flush steam after every frothing (`เช็ดแล้วไล่ไอน้ำตามหน้า 5`), giving 4 of 5 required facts. All six delivered answered responses were otherwise grounded by their cited spans.

The retest used 43,956 reported total tokens (42,775 input, 1,181 output). Median engine latency was 1,429 ms and maximum latency was 3,221 ms. The 90% answerable target was not reached, so the span-ID flag should remain off by default; no deploy or commit was made.
