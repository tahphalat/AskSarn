# Thai scan review in hosted beta

**Experimental, disabled by default. Raw OCR fails the public-enable gates.**
Only an existing HTTPS hosted upload beta with `ASKSARN_BROWSER_OCR=1`
offers this path. Leave the flag unset for normal use. Invite mode, cookie,
origin, quotas, document-scoped Gemini consent and provider flags are unchanged.
No provider is needed to extract, review or index text.

## Coverage and safety

* Use upright, printed, single-column Thai. Only pages with an empty text
  layer and drawing operations are offered. Any nonempty layer wins, even
  a header, page number or bad hidden text. A scanned region on such a page
  is outside this trial. Avoid handwriting, tables, faint photos, tiny text,
  arbitrary rotation, complex layouts and mixed languages. PDF rotation
  metadata is honored. There is no orientation retry or region merging.
* Selection is opt-in and restricted to wide desktop layouts with a fine
  pointer and fewer than two touch points. This is a UI precaution. Mobile,
  Safari, memory-pressure recovery and sustained multi-document use require
  separate testing. Users can keep only native pages of a mixed file.
* The host downloads a fixed same-origin review module only for candidates.
  Only after selection does it load the isolated frame and pinned WASM and
  model bytes. No CDN, model downloader or persistent OCR cache. The host
  and server check binary digests. The server checks core JS before embedding
  it in the hash-authorized bootstrap. The frame has an opaque origin,
  no connect permission and one classic Blob worker. Only this separate
  frame permits WASM. The PDF frame policy is unchanged. A fresh channel
  passes grayscale pixels directly from the PDF frame to the OCR worker.
  Replies must match the job, sequence and physical page. The main UI uses
  plain text and a textarea with spellcheck off.
* The existing 5 MiB file, 50 physical pages, 5 MiB streamed JSON and
  500,000-character document limits apply. Trial limits are five selections,
  one raster at a time, at most 2.4 MP per page, 2400 pixels per side,
  8 MP per embedded PDF image, 100,000 characters per OCR page. Use the
  LSTM engine, PSM 6, grayscale, scale up to 2.5 and nominal 180 dpi.
  The OCR batch has a 60-second deadline including 10 seconds for startup
  and at most 12 seconds per page. Initial PDF extraction, manual review
  and the original viewer have separate deadlines. The worker checks
  64 MiB of WASM linear memory after recognition. This cannot prevent
  transient browser or decoder allocation spikes. Require enforceable
  memory limits and real-device tests before any public enablement.
* Physical positions remain fixed. The optional `sources` string marks
  native (N), blank (B), reviewed OCR (O), skipped (S) and failed or
  low-confidence (F) pages. Empty slots stay empty. No drawing operations
  or a selected pure white raster indicates blank. Low confidence (below
  80/100) cannot be accepted. Scores above that threshold can still be
  wrong. Compare each page to the local original, correct it and confirm.
  Edits reset confirmation. The final button sends the filename, text
  and page codes. Fatal errors discard the job. Cancel, expiry and page
  exit release local resources. Deletion also removes the session snapshot.
* Provenance is client-declared and included in the revision. A verified
  citation means a quote matches accepted text, which may itself be wrong.
  The source note reports omissions. OCR citations and discovery links are
  labeled. Reload keeps session provenance and releases the local viewer.

## Pinned assets

The unmodified files in `vendor/` ship in the image. See `ocr_assets.PINS`
for exact SHA-256 values. Compare both binaries to the copies pinned in
`review.mjs` as well. The endpoints allowlist only the review module, the
generated frame, the two binaries and license text. To reproduce in a
fresh temporary directory, fetch the upstream files below and compare
them with the checked-in copies before use.

* [tesseract.js-core 7.0.0](https://www.npmjs.com/package/tesseract.js-core/v/7.0.0)
  from `npm pack --ignore-scripts tesseract.js-core@7.0.0`. Use
  `package/tesseract-core-lstm.js`, `package/tesseract-core-lstm.wasm`
  and `package/LICENSE` ([Apache 2.0](vendor/LICENSE-core)).
* Official [tessdata_fast 4.1.0 Thai model](https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/tha.traineddata)
  and [LICENSE](https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/LICENSE)
  ([Apache 2.0](vendor/LICENSE-tha)).
* Verify from the repo root with
  `python -B -c 'import ocr_assets as a; [a.verified(n) for n in a.PINS]'`.
  The four runtime responses total about 3.85 MiB raw and 1.90 MiB with
  local gzip compression. Actual transfer size depends on the host.

## Offline verification and blind capture

Use Python 3.12, requirements-test.txt, OpenSSL, Node, Playwright Core and
Chromium as in [the browser checks](../pdf-local/README.md). Set
`ASKSARN_CHROMIUM` and `ASKSARN_PLAYWRIGHT_CORE` if needed. Run
`python -B -m scripts.check_browser_upload` for native and OCR checks or
`python -B -m scripts.check_browser_ocr` for just the OCR integration.
The loopback server mocks Gemini and disallows its network transport.

Freeze the commit, model pins, fixture hashes and evaluation rules before
any independent run. Put only the PDFs in the input directory. Keep all
answer files on the scoring side. Capture uses the first five candidates
in physical order, records the raw textarea before any edit, skips each
page and cancels. It blocks document submission and requires zero provider
calls. A file without candidates has no OCR rows. Keep the resulting text
private. Record the browser, machine and SHA-256 of the new output file.

```sh
git rev-parse HEAD
python -B -m scripts.check_browser_ocr --input /blind/pdfs --out /private/raw.jsonl
sha256sum /private/raw.jsonl
# Only after sealing the raw output, on the scoring side
python -B -m scripts.score_browser_ocr --raw /private/raw.jsonl --truth /scoring/truth
```

Truth is one same-stem JSON file per PDF. Use a list of physical pages
starting at 1 with `page`, `kind`, `text` and literal `facts` strings
as in [mixed.json](../fixtures/ocr-dev/mixed.json). Native and blank
references are excluded from CER. Missing scans count as deletions.
Use separate sets for eligible and adverse documents. Compute Levenshtein
distance on NFC code points without whitespace, divided by total reference
length. Literal fact presence is a screening metric. Independently check
field association, conflicting values, omissions, abstentions, physical
citations, latency and memory. Keep reviewed-text scores separate.

| Synthetic development page | Confidence | Raw edits / characters | Exact facts |
| --- | ---: | ---: | ---: |
| Mixed 3, clean | 91 | 14 / 111 | 4 / 5 |
| Mixed 4, noisy and skewed 2 degrees | 92 | 13 / 111 | 4 / 5 |
| Mixed 5, sideways | 61 | 126 / 111 | 0 / 5 |
| Scan 1, same clean image as mixed 3 | 91 | 14 / 111 | 4 / 5 |

These variants of one synthetic passage give 37.61% CER and 12/20 facts.
Even the clean page missed ๘, reading ๕. The scripted correction replaces
the review field with known text to test indexing and citations. It supplies
no evidence of raw accuracy or human review quality. Public enablement
requires independent CER ≤5%, ≥98% exact facts, zero silently wrong critical
values, correct page and evidence mapping, no leaks and all regression
controls. Keep the flag off pending independent validation and review.
