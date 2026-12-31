// Run by check_browser_upload.py with a temporary native PDF and a mocked provider.
const assert = require("node:assert/strict");
const {chromium} = require(process.env.ASKSARN_PLAYWRIGHT_CORE || "playwright-core");

(async () => {
  const [, , origin, file] = process.argv;
  const browser = await chromium.launch({executablePath:process.env.ASKSARN_CHROMIUM});
  const page = await browser.newPage({ignoreHTTPSErrors:true});
  page.setDefaultTimeout(10000);
  const errors = [], requests = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", request => requests.push(request));
  const click = selector => page.locator(selector).click();
  const asks = () => requests.filter(r => r.url().includes("/ask/"));
  const turns = page.locator(".turn");
  const last = turns.last();
  try {
    await page.route("**/*", route => route.request().url().startsWith(origin + "/")
      ? route.continue() : route.abort());
    await page.goto(origin + "/upload-beta");
    await page.fill("#invite-code", "offline-code");
    await click("#invite-form button");
    await page.locator("#upload-file:enabled").setInputFiles(file);
    await click("#upload-submit");
    await page.locator("#upload-dialog").waitFor({state:"hidden"});
    const upload = requests.find(r => r.method()==="POST" && r.url().endsWith("/document"));
    const {pages} = upload.postDataJSON();
    assert.equal(pages.length, 2);
    assert(!upload.postData().includes("%PDF-"));
    assert.match(await page.innerText("[data-discover-upload]"), /Suggest questions/);
    await click("[data-discover-upload]");
    await page.locator("#gemini-consent-dialog").waitFor();
    assert.equal(asks().length, 0);
    await click("#gemini-consent-confirm");
    const chip = page.locator(".discovery-item .suggestion-chip");
    assert.match(await chip.innerText(), /cutoff/);
    assert.match(await last.innerText(), /Questions you can ask/);
    await chip.click();
    for (const [i, phrase] of ["14:30 on Thursday", "IT Desk"].entries()) {
      if (i) {
        await page.fill("#question", "Who handles guest Wi-Fi requests?");
        await click("#send-btn");
      }
      await turns.nth(i+1).locator(".answer-text").waitFor();
      assert((await last.innerText()).includes(phrase));
      assert.equal(await last.locator("blockquote").textContent(), pages[i]);
      await last.locator(".source-link").click();
      await page.frameLocator(".pdf-viewer iframe").locator(`canvas[data-page="${i+1}"]`).waitFor();
      await click(".pdf-viewer [data-close]");
    }
    await page.fill("#question", "What is the fee for lab access?");
    await click("#send-btn");
    await last.locator(".insufficient").waitFor();
    assert.match(await last.innerText(), /enough evidence/);
    assert.equal(await last.locator(".source-link").count(), 0);
    assert.equal(asks().length, 4);
    assert.equal(asks()[0].postDataJSON().cloud_consent, true);
    assert.deepEqual(errors, []);
    console.log("PASS English native PDF, suggestions, original quotes on pages 1 and 2, English abstention");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
