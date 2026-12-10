# Phase 5 · Should AskSarn use Gemini?

**Keep the public rules and local extractive option. Continue Gemini as an opt-in experiment.** The extra coverage looks useful for paraphrases and combining evidence. The projected token cost is small for these short documents. Human review, privacy controls and independent evaluation remain material costs.

## Same 60 development questions

AskSarn-Selectable dev v1 contains six synthetic documents, 42 answerable questions and 18 negatives. The project owner approved 52 AI-assisted verdicts for previously pending rows. [Approved verdicts](approved.csv) and the [recomputed comparison](matched.csv) record the final decisions.

| Strategy | Correct overall | Correct positives | False answers on negatives | Pipeline p50 / p95 ms |
|---|---:|---:|---:|---:|
| A Original rules | 18/60 (30.0%) | 0/42 | 0/18 | 2.96 / 3.86 |
| B Calibrated retrieval, same rules | 18/60 (30.0%) | 0/42 | 0/18 | 5.20 / 8.04 |
| C Naive passage | 19/60 (31.7%) | 19/42 | 18/18 | 7.33 / 39.72 |
| D Gated extractive | 34/60 (56.7%) | 16/42 | 0/18 | 7.03 / 8.89 |
| E Gemini 3.5 Flash-Lite | 56/60 (93.3%) | 38/42 | 0/18 | 1111.81 / 4014.67 |

E's automatic score was 33/60 before the 23 approved verdicts. E answered 38/60 versus D's 16/60. All 42 emitted spans passed provenance and all 38 emitted answers passed the final scoring. E had 3/42 false abstentions, one citation validation error and zero provider errors. [Paired decisions](paired.csv) show 22 improvements over D and 38 unchanged outcomes.

| Question type | D correct | E correct |
|---|---:|---:|
| Direct | 16/24 | 24/24 |
| Paraphrase | 0/12 | 10/12 |
| Multi-fact | 0/6 | 4/6 |
| Unanswerable | 18/18 | 18/18 |

[Document slices](metrics.csv) show 10/10 on leave and remote work and 9/10 each on equipment, handbook, medical and meeting. The review queue is empty.

## What changed and what failed

D2-07 combines the team lead with the separate 14-calendar-day limit. D6-07
combines a Thai gate location with the English weekday shuttle time. D abstained
on both. Retrieval supplied the same pages to each strategy.

| Case | First observed problem | Outcome |
|---|---|---|
| D3-07 | The proposed medical quote joined two lines on page 3 with a space. Literal validation caught it. | Error retained, zero credit |
| D4-07 | Approval was retrieved but the pickup page was missing. | Abstention |
| D5-06 | Confirmation and check-in were both present. Resolving “small room” may be difficult. The model's reason is unknown. | Abstention |
| D6-06 | The Thai course question missed the English allowance on handbook page 8. | Abstention |

## Operating decision

60 generation calls, no retries, 59 delivered decisions. Provider p50/p95 was
1.108/4.011 seconds. The local question pipeline measured 1.112/4.015 seconds
including provider time. These are single-run measurements without browser or
upload. A–D incur no model API fee and respond in milliseconds.

Usage was 26,051 input and 4,095 candidate tokens, totaling 30,146. No separate
thinking or cache breakdown was reported. Including the rejected output gives
511 tokens per delivered decision. At [Google standard prices](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite)
checked 11 December 2026, hypothetical spend is USD 0.01805 for this run,
or USD 0.000306 per delivered question, 0.0306 per 100 and 0.306 per 1,000.
Actual charges are unknown. The project owner confirmed free-tier use.

The reviewed gain warrants further local evaluation. Six short, seen documents,
one generation per case and only 18 negatives cannot establish reliability on
unseen policies.
Keep cloud and private uploads off on Render. No deployment was attempted.

[Reproduce and interpret the results](METHOD.md) · [Render decision and rollback](OPERATIONS.md)
