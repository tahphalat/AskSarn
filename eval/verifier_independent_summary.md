# AskSarn experiment C

This was a **frozen diagnostic replay** of 18 synthetic Thai cases using local `qwen3:4b-instruct-2507-q4_K_M`, the saved V1 prompt, and the same questions, quotes, and page contexts. No answers were regenerated. See the [per-case results](verifier_independent_results.json).

| Metric | V0 control | V1 | C |
|---|---:|---:|---:|
| Unsupported single-fact cases accepted | 3/4 | 3/4 | **0/4** |
| Incomplete multi-part cases accepted | 4/4 | 4/4 | **3/4** |
| Supported cases wrongly rejected | 3/10 | 2/10 | **2/10** |
| Model errors, including invalid outputs | 0/18 | 0/18 | **0/18** |

C wrongly rejected `refund-1` and `refund-2`, including one explicit negative answer. Both gates failed. The single-fact gate allows at most one false rejection, and the full gate also requires zero accepted incomplete cases. **Keep V0 as the control.**

C's first verifier call took about **31 seconds** (`renewal-2`, 31,000.27 ms). Verifier p50 was 139.49 ms and nearest-rank p95 was 31,000.27 ms across 18 calls. These are verifier-only timings. V0 and V1 timings were saved in an earlier run. This experiment provides no fresh holdout or end-to-end performance measurement.
