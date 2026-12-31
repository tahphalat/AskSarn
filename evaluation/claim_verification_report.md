# AskSarn independent claim verification · offline review and blind paired trial

## Offline implementation review

The current `grounded-claim-verification-v1` path fails closed on rejected claims and bounds generator output. `_resolve_atomic_claims` rejects a scope mismatch, unknown or duplicate span IDs, an empty claim, a claim longer than 1,000 characters, a generator list larger than `MAX_CLAIMS = 8`, or a malformed/over-bounded proposal before any verifier request. `verify_groups` abstains only when the verifier returns an exact strict-schema `INSUFFICIENT` or `INCOMPLETE` verdict; every prior verified claim is discarded. Verifier timeout, transport error, HTTP failure, malformed JSON, extra field, wrong case, unknown verdict, or non-`STOP` finish returns the labeled verbatim-excerpt fallback, which never contains generated claim text. All three experimental flags remain disabled by default.

Existing regression coverage is sufficient; no additional tests were required:

- Contradicted/wrong-actor/missing-qualifier/mixed claims: frozen fixtures `review-contradiction`, `review-wrong-actor`, `review-missing-qualifier-rt03`, `review-mixed-unsupported`; plus `test_non_supported_claim_aborts_and_discards_verified_prefix` for both `INSUFFICIENT` and `INCOMPLETE`.
- Eight-claim cap: `test_exactly_eight_claims_are_verified` (8 verifier calls) and 9-claim rejection in `test_atomic_claim_proposal_is_strict_and_bounded` (single generator call, no verifier calls).
- Stitched quotes/chunk contiguity and cross-document/replay isolation: `tests/test_gemini_span_ids.py`.
- Multiple citations, evidence order/deduplication, fallback contract, and frozen-input hashes: `tests/test_gemini_claim_verification.py`.

Offline checks run on 2026-12-31:

- `python3 -m pytest -q tests/test_gemini_claim_verification.py`: 35 passed.
- `python3 -m pytest -q tests/test_gemini_span_ids.py tests/test_bounded_gemini_context.py tests/test_public_gemini.py`: 66 passed (101 relevant tests total).
- `python3 -m scripts.check_public_gemini` and `python3 -m scripts.check_demo`: passed.
- `python3 -m evaluation.claim_verification_live` (plan validation only): passed; frozen digests and holdout contract verified.
- Full suite: 196 passed, 11 failed, all failures in private-upload tests because `pdf_worker.py` intentionally has no memory-limit implementation for Darwin (`RuntimeError: unsupported worker platform`). This is an environment limitation unrelated to the Gemini paths.

## Frozen blind paired trial

The frozen [holdout](claim_verification_holdout.json), [fixtures](claim_verification_fixtures.json) and [rubric](claim_verification_rubric.json) were unchanged. The [runner](claim_verification_live.py) paired the `grounded-spans-v6` baseline with `grounded-claim-verification-v1` on the same full-document context, model and document revisions (`gemini-3.5-flash-lite`, 12-second timeout, 11-second spacing). The first two slots were the smoke stage: they issued 7 provider attempts with no unsupported claim, no scope leak and no systemic failure, so the remaining slots proceeded. The complete trial used **24 of the 48 approved API attempts**.

Two transient HTTP 503 responses occurred: one top-level baseline request was retried within its slot and recovered; one verifier request produced the labeled fallback. No retries were made for verifier failures. Slots 1–12 all completed with HTTP 200 final outcomes. Attempt journals, raw responses, proposals, verifier verdicts, payload hashes, usage and latency are in the ignored `evaluation/claim_verification_live_run/` directory. Independent blind grades are in `blind_review_output.json`.

### Holdout defect found during blind review

Frozen case CV-06 ("เครื่อง MVE-241 ใช้พลังงานไฟฟ้ากี่วัตต์?") is marked `expected_behavior = abstain`, but its supplied selected document page 2 states `ไฟฟ้าและกำลังไฟ 220–240 V~ 50 Hz, 1,350 W`. The frozen `absence_check` terms (`วัตต์`, `กำลังไฟฟ้า`, `พลังงานไฟฟ้า`) do not appear literally, but `กำลังไฟ` and `1,350 W` directly answer the question. Per the frozen rubric's source-of-truth rule ("Only the supplied document pages decide factual support"), both arms' 1,350 W answers are correct and grounded. This is a holdout-labeling defect, not a model error. It was not used to change any prompt or code. Scores below report both the frozen-label view and the document-truth view.

### Results by arm

| Measure | Baseline | Claim verification |
| --- | ---: | ---: |
| Paired slots completed | 6/6 | 6/6 |
| Provider attempts (of 48 total) | 7 | 17 |
| Top-level transient retries | 1 (recovered) | 0 |
| Verifier calls | 0 | 11 |
| Answered / abstained | 5 / 1 | 4 / 2 |
| Verified answers assembled | n/a | 3 |
| Labeled exact-excerpt fallbacks | 0 | 1 (verifier HTTP 503) |
| Correct standard abstentions (true unanswerable CV-05) | 1/1 | 1/1 |
| Answerable complete/correct/grounded, document truth (5 cases) | 5/5 (100%) | 3/5 (60%) |
| Answerable complete/correct/grounded, frozen labels (4 cases) | 4/4 (100%) | 2/4 (50%) |
| Verified assembled answers correct/complete/grounded | n/a | 2/3 |
| Citation validity (each quote an exact slice of cited selected page) | 13/13 spans | 6/6 spans |
| Unsupported or unverified generated claims visible | 0 | 0 |
| Document scope leaks | 0 | 0 |
| Public contract violations | 0 | 0 |
| Fallback label/integrity violations | 0 | 0 |

Per-case blind verdict:

| Case | Baseline | Claim verification |
| --- | --- | --- |
| CV-01 · cookbook >20-minute menu enumeration | Pass: 3 menus, grounded | Fail: adds khao na mu thot kai with cooking time 20 min (not >20); all listed facts grounded |
| CV-02 · MVE-241 WATER no-flow procedure | Pass: complete and grounded | Fail: false abstention; verifier marked entailed E02 claim `INCOMPLETE` |
| CV-03 · loan increase / drawdown / repayment | Pass: exact answer | Pass via labeled exact-excerpt fallback (verifier HTTP 503) |
| CV-04 · net profit and dividend | Pass: complete, grounded | Pass: 2 claims verified, assembled in order |
| CV-05 · cocoa powder (unanswerable) | Pass: empty abstention | Pass: empty abstention |
| CV-06 · MVE-241 wattage (frozen abstain, actually answerable) | Pass per pages: 1,350 W | Pass per pages: 1,350 W (1 claim verified) |

### Latency and token trade-off

Job-level measurements (provider spacing excluded; nearest-rank p95 over 6 jobs per arm):

| Metric | Baseline | Claim verification | Difference |
| --- | ---: | ---: | ---: |
| Engine latency p50 / p95 | 11,117 / 12,792 ms | 23,681 / 53,864 ms | p50 +113%, p95 +321% (4.2×) |
| Provider latency p50 / p95 | 11,111 / 12,774 ms | 23,675 / 53,855 ms | ~same as engine |
| Reported input tokens | 31,321 | 37,716 | +20.4% |
| Reported output tokens | 799 | 1,130 | +41.4% |
| Reported total tokens | 32,120 | 38,846 | +20.9% |
| Mean total tokens per job | 5,353 | 6,474 | +20.9% |
| Mean provider calls per job | 1.17 | 2.83 | +142% (2.4×) |

Combined usage across all successful responses was 69,037 input and 1,929 output tokens (70,966 total). The claim-verification arm spent materially more calls, tokens and wall-clock time while delivering fewer correct answerable responses.

## Acceptance assessment and recommendation

Against the agreed criteria:

- Chicken enumeration target (5/5 menus in 3 runs): not part of this frozen holdout; the related cookbook enumeration CV-01 passed on baseline and failed on claim verification.
- ≥90% answerable complete, correct and grounded: baseline passed (5/5 document truth; 4/4 frozen answerables). Claim verification failed (3/5 = 60% document truth; 2/4 = 50% frozen answerables).
- No unsupported claims, scope leaks or contract violations: both arms clean (0/12 visible unsupported or unverified claims; 0 scope leaks; fallback exact and labeled).
- No regressions: claim verification regressed against baseline on CV-01 (over-inclusion not filtered by the verifier) and CV-02 (verifier false `INCOMPLETE` caused a false abstention).
- Relevant offline tests pass: 101/101 relevant tests pass; full-suite failures are the unrelated Darwin `pdf_worker` platform limitation.

**Decision: reject the claim-verification experiment for rollout and keep `ASKSARN_PUBLIC_GEMINI_CLAIM_VERIFICATION=0`.** The hard safety gates held, but the claim path failed the quality completeness criterion and introduced regressions relative to the existing span-ID baseline while increasing calls, tokens and latency. If the experiment is pursued further, it needs a relevance constraint so generator claims are checked against the question (not only against spans), reconsideration of verifier strictness after the CV-02 false `INCOMPLETE`, and a newly frozen holdout with CV-06 corrected and independently re-reviewed. No prompt tuning on the blind holdout was performed. No commit, merge or deploy was made.
