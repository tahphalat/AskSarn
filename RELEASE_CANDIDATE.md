# AskSarn release candidate

## Review

The intended release PR targets `main` from `feat/rag-reliability`.
The feature branch includes the multi-domain demo and RAG reliability commits.
At the last fetch, `origin/main` was an ancestor of the feature branch.
`origin/develop` was also an ancestor and lagged main. Review the PR diff
and required checks before approving a merge. Local develop may differ from
the remote branch.

## Existing Render service

Use `asksarn-demo`. A merge to main may trigger deployment after checks pass.
Obtain release approval before merging. Verify the deployed health revision
and run `python scripts/check_release.py https://asksarn-demo.onrender.com`.

Recommended environment configuration for sample answers

- `ASKSARN_ALLOW_CLOUD=1`
- `ASKSARN_PUBLIC_GEMINI=1`
- `ASKSARN_PUBLIC_CONTEXT_PAGES=7`
- `ASKSARN_PUBLIC_GEMINI_RPM=6`
- `ASKSARN_PUBLIC_GEMINI_CONCURRENCY=2`
- `ASKSARN_PUBLIC_GEMINI_MAX_CALLS=200`
- `ASKSARN_PUBLIC_GEMINI_TIMEOUT=12`
- `GEMINI_API_KEY` from the service secret store
- `ASKSARN_PRIVATE=0`
- `ASKSARN_UPLOAD_BETA=0`

For a separately approved restricted beta, configure a strong secret
`ASKSARN_UPLOAD_CODE`, the exact HTTPS `ASKSARN_UPLOAD_ORIGIN` and
`ASKSARN_UPLOAD_BETA=1`. Set `ASKSARN_UPLOAD_SANDBOX_READY=1` after confirming Linux network namespace support,
filesystem/process isolation and hosting abuse controls first. The upload
endpoint rejects parsing when the hosted namespace probe fails. Use one
worker and one instance for the in-memory session store. Disable uploads
with the beta flag or disable Google processing with the cloud flags.
Verify a synthetic upload, consent, citation download, isolation and
deletion on the authorized service. Keep beta disabled if isolation
cannot be established.

## Local verification

Run the offline pytest suite and demo smoke checks with cloud flags off.
The GitHub Actions workflow builds the production image and checks its
release endpoints. Do not expose credentials in logs or PR descriptions.

The known JC-04 live answer omitted the four-hour chilling requirement.

## Integrated upload candidate (develop review)

The main chat uses the same restricted beta session endpoints. Upload remains
disabled by default. Use `ASKSARN_UPLOAD_BETA=0` for the initial deployment.

Before enabling uploads on asksarn-demo:

- Set the public Gemini and cloud flags, model and secret API key as above.
- Set a strong secret `ASKSARN_UPLOAD_CODE` and the exact HTTPS
  `ASKSARN_UPLOAD_ORIGIN`. Use a single worker and instance.
- Require a verified Linux bubblewrap runner with network, mount, user and
  PID namespaces, read-only runtime and worker mounts, bounded temporary
  storage, process and memory quotas, and timeout enforcement.
  The current production Dockerfile does not install bubblewrap. Render's
  namespace and resource capabilities are unverified. Leave
  `ASKSARN_UPLOAD_SANDBOX_READY` and `ASKSARN_UPLOAD_BETA` disabled.
  A dedicated sandbox-capable single-instance container is the smallest
  alternative if Render cannot provide these controls. Obtain approval first.
- After an approved deployment, check /health and the public demo. Once
  isolation is independently verified and beta is approved, enable the flags,
  upload a synthetic PDF and test access code, consent, discovery, citations,
  cross-session rejection, expiry and deletion. Confirm no private data in logs.
- To roll back, set `ASKSARN_UPLOAD_BETA=0`, redeploy the last reviewed image
  if required, and verify sample Q&A. Restart discards all memory-only uploads.
  Deleting an upload cannot remove content already transmitted to Google.
