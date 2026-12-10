# PR6 frozen evaluation protocol

Evaluated application revision: a4b4706e784aedeb6ca276a7ff7efef3f84f0da7.
Gemini 3.5 Flash-Lite uses grounded-v1 and the PR5 JSON schema and validation.
D runs the original gated extractive selector. Both use positive trigram overlap
and the first three ranked pages of the policy explicitly named in the question.
Scope is resolved from the question title. The scoring key does not set scope.

| External input | SHA-256 |
|---|---|
| audio-room.pdf | 55db1fb51f50af5474e1a2eaa84998fb43b952f71643fb9bffd7e428c97bb9a0 |
| live-room.pdf | ef7e95a29422a1d1e851bfcec218d1b998a4e684091564559fd8602611c3b622 |
| holdout_key.json | f0c5f376a4e91825a5d6fc47beccaeff82b845b853a5ed2f8ea3e65b8e30427b |

The same documents and questions appeared in earlier AskSarn experiments.
This is a frozen comparison with the PR5 configurations on a previously seen
holdout set. The results do not establish independent generalization.
PR5 dev results are stored separately.

Preflight checks 12 unique cases (7 positives and 5 negatives) and PDF page
provenance for gold quotes with the existing evaluation normalization. It writes
a separate question-only file with trusted scope and a manifest before inference.
Inference sends only the question and ranked text with candidate IDs. D receives
the verified identical ranking. Per-case external journals reserve a call before
sending and retain the first prediction. A quota rejection can resume after its
recorded delay. Uncertain calls and recorded predictions are skipped.

Score all required facts, including conditions, time, units and negation. A
successful answer needs verbatim citations on supporting physical pages in the
selected PDF. Equivalent support can pass AI-assisted review. An answer on a
negative case counts as unsupported. An abstention scores only on negatives.
Errors receive zero credit and are tabulated separately. Uncertain judgments
contribute zero to the lower bound and one to the upper bound. Report citation
provenance separately from support for the complete answer.

## Commands from the PR6 worktree

```powershell
$py = "$HOME\.codex\worktrees\render\AskSarn\.venv\Scripts\python.exe"
& $py -X utf8 -m evaluation.frozen_release freeze "$HOME/Downloads" "$HOME/Downloads/AskSarn-PR6-run"
$env:ASKSARN_ALLOW_CLOUD = '1'
$env:ASKSARN_ANSWER_STRATEGY = 'gemini'
$env:GEMINI_MODEL = 'gemini-3.5-flash-lite'
& $py -X utf8 -m evaluation.frozen_release infer "$HOME/Downloads" "$HOME/Downloads/AskSarn-PR6-run" --config "$HOME/.codex/worktrees/gemini/AskSarn"
```

For a quota pause repeat only the infer command with the same external journal
after quota is available. The source PDFs, key, journal and credential remain
outside the PR6 checkout. Measured latencies cover in-process answer work from
ranking through validation and any Gemini network time. They exclude PDF load,
pacing, browser and HTTP application overhead.
