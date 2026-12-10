# Render decision · keep the public demo local to the service

**No dashboard change is required.** Verify the existing service follows main and its
existing CI gate. Keep the current start command, PORT and /health. Do not attach a
Gemini secret. Public /ask uses bundled synthetic documents and rules. Private
uploads are loopback-only and are refused on Render even with flags enabled.
Do not remove that restriction as part of a release.

| Variable | Recommended Render state | Local synthetic experiment only |
|---|---|---|
| ASKSARN_PRIVATE | absent or 0 | 1 |
| ASKSARN_ALLOW_CLOUD | absent or 0 | 1 |
| ASKSARN_ANSWER_STRATEGY | absent or rules | gemini |
| ASKSARN_ANSWER | absent | legacy local selector |
| GEMINI_MODEL | absent | gemini-3.5-flash-lite |
| GEMINI_API_KEY | absent | backend environment only |
| RENDER | platform managed | absent |

Expected public Gemini budget is **zero requests and USD 0 in model spend**.
Hosting costs are separate. The local project's free status was owner-confirmed.
Exact remaining RPM, TPM, daily allowance and invoice are unknown. Check AI Studio
before resuming. A single serial journal permits at most 65 reserved attempts for
60 development questions. This is not a service-wide spending control.

A public cloud release would need a separately reviewed design for access limits,
per-user and global budgets, concurrency, interruption, quota monitoring, privacy
notice and retention. There is no public Gemini route. A private file may contain
personal information even when only ranked pages are sent. Google can receive the
whole text of a short document and may retain or use it. Local deletion cannot undo
transmission. Keep experiments synthetic. Never put keys in browser code or logs.

The private experimental UI asks for consent per question. Cancellation keeps
related search local. Errors are visible, with no silent answer fallback. Missing
support can yield a real abstention. Interactive requests are single attempts.
Only the evaluation journal retries transient HTTP failures.

## After a separately authorized release

1. Verify the deployed SHA and successful CI. Check /health reports ready.
2. Run `python scripts/check_release.py https://asksarn-demo.onrender.com` against the
   intended public revision. Verify /private gives 404, travel cites page 2, pets
   abstains and scoped results open the correct synthetic PDF.
3. Check that no provider traffic or secrets are present. If checks fail, pause
   releases, restore the previous known-good deployment in Render and restore
   the safe environment above. Repeat checks and reconcile main before resuming
   auto-deploy. Rotate any exposed credential through its owner.
4. For local rollback stop the server, disable cloud, remove the key from the
   process, select extractive or rules and restart. See [the guide](../../GEMINI.md).
