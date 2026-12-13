# Public demo development QA

Base: `f7b1af5` (`feat/public-demo-ux`), which includes the existing Gemini
integration through `a4b4706`. The available Stitch archive was
`stitch_asksarn_thai_pdf_chat.zip`. The desktop and mobile second-screen exports
show the pinned composer, answer-first layout and expandable evidence used here.
The separately named `(2).zip` was unavailable.

## Browser

The local FastAPI app was exercised in Chromium at 1280×720 and 390×667 with
public Gemini disabled. Both viewports passed typed Thai, editable suggestions,
one submission while pending, changing the active document mid-request, source
and citation URL checks against real PDF responses, draft retention after an
injected HTTP 503, and Send reachability while scrolling a long conversation.
The mobile viewport was simulated. Physical Thai IME and keyboard behavior and
the production revision were unverified.

To repeat, install `playwright-core` in a scratch Node environment, point
`ASKSARN_PLAYWRIGHT_CORE` to its package directory and `ASKSARN_CHROMIUM` to the
Chromium executable. Run the local app with public Gemini off, set
`ASKSARN_DEMO_URL` to its loopback URL, then run
`node scripts/check_public_browser.cjs`.

## Public sample smoke

Run `python -m scripts.check_public_gemini`. Numbers in brackets are ranked PDF
pages. Legacy retrieval uses the existing scoped search threshold. The legacy
training UI displays a related excerpt. The mocked Gemini transport returns
prewritten responses only when the supplied candidates contain the fixture quote.
Semantic expectations (such as when the 15-day period starts and which part has
no evidence) are recorded separately from the quote checked by the validator.

| Case | Legacy pages | Gemini pages | With candidate synonyms | Legacy UI | Mocked Gemini |
| --- | --- | --- | --- | --- | --- |
| Travel deadline, direct | [2] | [2] | [2] | 30-day rule answer | Fixture match |
| Travel deadline, paraphrase | [] | [2, 1] | [2, 1] | Abstains | Fixture match |
| Training attachment, direct | [2, 1] | [2, 1] | [2, 1] | Related excerpt | Fixture match |
| Training approval, paraphrase | [] | [1] | [1, 2] | Abstains | Fixture match |
| Training attachment asked of travel PDF | [] | [2, 1] | [2, 1] | Abstains | Abstains |
| Training deadline and unsupported taxi ceiling | [2] | [2, 1] | [2, 1] | Related excerpt, no coverage of the taxi ceiling | Fixture match, explicitly flags the unsupported part |
| Wi-Fi password | [] | [] | [] | Abstains | Abstains, no generation call |

Legacy search missed evidence for two of five questions with a supported part.
Gemini retrieval had zero misses on those five and the semantic fixtures had
zero mismatches. Expansion recovered zero missing pages and introduced an
extra page for training approval, so it was left out of the request path. The
wrong-document case shows that positive overlap can retrieve unrelated pages.
Actual Gemini answer quality, including unsupported compound parts, still
requires live semantic review. The frozen evaluations were left intact.
