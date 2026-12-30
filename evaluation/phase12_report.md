# AskSarn Phase 1.2 · bounded full-document context

## Implementation and experiment

`ASKSARN_PUBLIC_GEMINI_FULL_DOCUMENT=1` opts scoped public Gemini into the candidate strategy. A document with readable, sequential physical pages qualifies if the source text fits 4,000 characters per page and 12,000 characters in total. The candidate keeps the diagnostic’s top-seven ranked prefix, then appends the remaining pages in physical order. With zero overlap it uses physical order throughout. Documents that do not qualify fall back to the local app’s existing top-three ranking. The engine still requires literal citations against the actual text sent, checks document scope, and requires an empty answer and evidence list for abstention.

The completed enumeration diagnostic was reviewed in Codex Cloud, thread `6b34f895-76dc-83ec-a55d-1c3ca7cb708d`. Its context coverage rose from 19/27 to 27/27 facts. That report used checkout `3066eee975c0a6e9061715cf585416aa6d6eb64c`. This trial ran on local `253d9947bd4fa1229ddcad4ffc628a16c58d1aea`, whose shipped default is top three. The evaluation-only ranked-seven arm replicates the diagnostic’s context selection for these documents. Both live arms use the local engine’s exact citation validator and identical public `grounded-v1` prompt, `gemini-3.5-flash-lite` model, output schema and 12-second timeout. Each PDF fits both context limits, with 9,294–10,546 source characters per document. The historical cloud scores describe evidence availability, and the paired live trial measures user-facing answers.

The [independent holdout](phase12_holdout.json) was frozen before any provider request. Its SHA-256 is `5d7f85fbc7bd9146cc70ffae58eb2ea73ac01ae2a03cf662aeeebbfdfa42db4d`. It has six answerable cases and two abstentions across the cookbook, coffee manual and financial report. The chicken-menu question is a separate anchor, with three runs per arm. An answer passes only if it provides every required fact supported by a valid in-scope citation. An abstention passes only when both fields are empty. Independent reviewers checked the anchor and holdout against their PDF passages.

The [runner](phase12_live.py) validates all gold quotes via the existing ingestion path, alternates arm order by pair and writes one journal per attempt. The first four requests form the smoke test. Its full-document anchor passed. Both arms had direct-lookup citation errors with the correct number in the rejected proposals, so the comparison continued with the same validator and prompt. Request 09 returned HTTP 503. Continuation started at request 10 with the same hashed inputs and counted request 09 against the global cap. Each numbered slot was attempted at most once.

The [run directory](runs/phase12-live-01/) holds raw provider responses, answer and citation proposals, evaluator judgments, context page IDs, payload hashes, request counts, provider-reported usage and latency. It is in the ignored evaluation runs directory. The offline plan can be checked with `python -B -m evaluation.phase12_live`. The full test suite passed **144 tests** on Linux, including 20 new regression cases.

## Live results

| Measure | Ranked top-7 | Full document |
| --- | ---: | ---: |
| Requests attempted | 11 | 11 |
| HTTP 200 / HTTP 503 | 9 / 2 | 10 / 1 |
| Chicken-menu anchor fully correct and cited | 0/3 | 1/3 |
| Answerable holdout complete and cited, all attempts | 2/6 | 3/6 |
| Answerable holdout complete and cited, HTTP 200 only | 2/4 | 3/5 |
| All answerable runs complete and cited, including anchor | 2/9 | 4/9 |
| Correct holdout abstentions | 2/2 | 2/2 |
| Citation validator rejections | 4 | 4 |
| Engine latency p50 / p95, HTTP 200 only | 2.001 / 3.113 s | 2.252 / 7.528 s |
| Provider latency p50 / p95, HTTP 200 only | 1.997 / 3.107 s | 2.245 / 7.520 s |
| Reported input / output tokens | 27,051 / 1,727 | 47,692 / 2,117 |
| Mean reported total tokens per HTTP 200 | 3,198 | 4,981 |

Latency uses the sample median and nearest-rank p95, excluding the inter-request wait. With 9–10 successful responses per arm, the p95 is the slowest measured response. The provider reported 28,778 total tokens for ranked and 49,809 for full. The mean per response rose by about 56%. All 22 attempts finished with an HTTP response, including three transient 503s. The experiment made zero retries.

The full-document anchor had five of five ingredient passages in context on every run. Ranked top-7 had four of five and omitted cookbook page 6. All three full-document drafts listed exactly five correct menus. One passed with ingredient citations on pages 3, 4, 6, 7 and 11. The other two stitched noncontiguous text into a quote and were rejected. Every ranked draft named the five unique menus, with teriyaki repeated in two. Only one ranked answer passed the literal validator, and it used the table of contents for the chicken-and-egg recipe instead of a passage supporting the ingredient claim.

| Holdout | Ranked top-7 | Full document |
| --- | --- | --- |
| H12-01 · enumerate recipes with at least 24 mL mirin | HTTP 503 | Complete, all three ingredients and amounts cited |
| H12-02 · small-pan yakisoba paraphrase | Complete | HTTP 503 |
| H12-03 · cookbook scope trap | Correct abstention | Correct abstention |
| H12-04 · 32 mL espresso lookup | Correct draft, citation rejected | Correct draft, citation rejected |
| H12-05 · restart and recurring E02 | Citation rejected, initial procedure misstated in draft | Complete draft, citation rejected |
| H12-06 · unknown water-hardness limit | Correct abstention | Correct abstention |
| H12-07 · accounting year-end lookup | HTTP 503 | Complete and cited |
| H12-08 · R&D policy and cost | Complete and cited | Complete and cited |

All five holdout pairs with HTTP 200 in both arms had the same strict verdict. The unadjusted holdout difference includes three 503s in different pairs and does not establish a quality gain. The candidate had zero unsupported claims in delivered answers and zero scope leaks. No relative direct-lookup regression was observed, but H12-04 failed both arms and H12-07 lacked a ranked response, so direct-lookup non-regression remains unproven. Exact citation checks identified flattened newlines and omitted intervening text as the main delivery failures. See the [independent grades](runs/phase12-live-01/holdout_review.json) for per-claim adjudication.

## Recommendation

**Revise before approving.** Whole-document context restored the anchor’s missing ingredient evidence, but the 1/3 anchor pass rate and 4/9 strict answerable rate miss the 3/3 and 90% thresholds. Keep the flag off by default. Next, test an approach where the model selects IDs for contiguous source spans and the server reconstructs verbatim citations. Use the exact-quote, direct-lookup and scope-abstention regressions, then repeat the paired live trial under a new approved budget before considering rollout.
