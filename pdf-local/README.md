# Local PDF proof of concept

This directory is intentionally unattached to FastAPI and the deployed upload UI. The offline test server provides the frame CSP and CORS headers. Keep the frame sandboxed with only `allow-scripts`; PDF.js gets local bytes through a port, with no HTTP access from the worker or frame. In Chrome, an opaque-origin classic Blob worker starts while a minimal module Blob worker fails with an error event before its script can emit a message. The proof of concept therefore uses a classic IIFE bundle and waits for PDF.js readiness with a five-second deadline.

The display build is the official `pdfjs-dist@6.5.438` `build/pdf.min.mjs`. The classic worker is the matching official `build/pdf.worker.min.mjs` bundled with `esbuild@0.25.12`. To rebuild it from a temporary dependency directory (replace the first path with the pinned package's worker):

```sh
esbuild /path/to/pdfjs-dist/build/pdf.worker.min.mjs --bundle --minify \
  --format=iife --platform=browser --define:import.meta.url=self.location.href \
  --legal-comments=inline --outfile=pdf-local/pdf.worker.classic.js
```

Run the Chrome check with `node scripts/check_pdf_local.cjs fixtures/pdf-local-thai-three-page.pdf`. Supply `ASKSARN_PLAYWRIGHT_CORE` and `ASKSARN_CHROMIUM` when the dependencies are outside their normal locations. The fixture uses the cover and ramen page from `new_documents/japanese-cookbook.pdf`, with a blank physical page inserted between them. The test selects a local file, checks the page text and citation target, verifies the opaque worker and absence of HTTP requests after loading assets, tries fetch from the frame and worker as negative controls, and checks the timeout for a silent worker.

## Chrome diagnostic

The original trace reached the iframe's ready message at opaque origin `null`. It then created the Blob module worker, which emitted an error with no message and never sent PDF.js's ready event. The outer diagnostic deadline expired after 12 seconds. A separate 404 was the browser's favicon lookup. Chrome emitted no CSP violation for worker startup. With the same iframe and unchanged CSP, a minimal classic Blob worker reported ready, while a minimal Blob module worker failed the same way as the original PDF.js worker.

The fixed probe verifies Thai text from pages 1 and 3, an empty physical page 2, a citation button rendering page 3 on canvas, and no HTTP requests after the trusted assets load. Intentional fetches from the parser and viewer are blocked, and a silent worker returns a bounded timeout. Safari/iOS and hosted behavior have not been tested.
