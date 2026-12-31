const assert = require("node:assert/strict");
const {chromium} = require(process.env.ASKSARN_PLAYWRIGHT_CORE || "playwright-core");

(async () => {
  const origin = process.argv[2];
  const browser = await chromium.launch({executablePath:process.env.ASKSARN_CHROMIUM});
  const page = await browser.newPage({ignoreHTTPSErrors:true});
  page.setDefaultTimeout(9000);
  const requests = [], errors = [];
  page.on("pageerror", e => errors.push(e.message));
  page.on("request", r => requests.push(r));
  await page.route("**/*", route => route.request().url().startsWith(origin + "/")
    ? route.continue() : route.abort());
  const uploads = () => requests.filter(r => r.method() === "POST" && r.url().endsWith("/document"));
  const asks = () => requests.filter(r => r.url().includes("/ask/"));
  const click = selector => page.locator(selector).click();
  async function submit(path = "fixtures/pdf-local-thai-three-page.pdf") {
    await page.setInputFiles("#upload-file", path);
    await click("#upload-submit");
  }
  try {
    await page.goto(origin + "/upload-beta");
    await page.fill("#invite-code", "offline-code");
    await click("#invite-form button");
    const worker = "**/pdf.worker.classic.js";
    await page.route(worker, route => route.fulfill({body:"/* silent */", contentType:"text/javascript"}));
    await submit();
    await page.locator("iframe").waitFor({state:"attached"});
    await click("#upload-cancel");
    await page.locator("iframe").waitFor({state:"detached"});
    await click("[data-upload-open]:visible");
    await submit();
    await page.locator('#upload-status[data-error="true"]').waitFor();
    assert.equal(uploads().length, 0);
    await page.unroute(worker);
    for (const path of process.argv.slice(3)) {
      await submit(path);
      await page.locator('#upload-status[data-error="true"]').waitFor();
      assert.equal(uploads().length, 0);
      assert.equal(await page.locator("iframe").count(), 0);
    }
    await submit();
    await page.locator("#upload-dialog").waitFor({state:"hidden"});
    assert.equal(uploads().length, 1);
    const [upload] = uploads();
    assert.equal(upload.headers()["content-type"], "application/json");
    const payload = upload.postDataJSON();
    assert.deepEqual(Object.keys(payload).sort(), ["name", "pages"]);
    assert.equal(payload.pages.length, 3);
    assert.match(payload.pages[0], /ครัวญี่ปุ่น/);
    assert.equal(payload.pages[1], "");
    assert.match(payload.pages[2], /ราเม็งโชยุ/);
    assert.equal(await page.frames()[1].evaluate(() => self.origin), "null");
    await click("[data-discover-upload]");
    await click("#gemini-consent-cancel");
    assert.equal(asks().length, 0);
    await click("[data-discover-upload]");
    await click("#gemini-consent-confirm");
    await click(".source-link:visible");
    await page.frameLocator("iframe").locator('canvas[data-page="3"]').waitFor();
    await click("dialog:has(iframe) button");
    await page.fill("#question", "ราเม็งโชยุทำอย่างไร");
    await click("#send-btn");
    await click("#gemini-consent-confirm");
    await page.locator(".source-link").nth(1).waitFor();
    assert.match(await page.locator(".source-link").nth(1).innerText(), /หน้า 3/);
    assert.equal(asks().length, 2);
    for (const r of asks()) {
      assert.deepEqual(Object.keys(r.postDataJSON()).sort(), ["cloud_consent", "question", "revision"]);
    }
    const responses = await page.locator(".source-excerpts").allTextContents();
    assert.equal(responses.length, 2);
    assert(responses.every(t => t.includes(payload.pages[2].slice(0, 40))));
    await page.reload();
    await click("[data-upload-list] [data-doc]:visible");
    assert.match(await page.innerText("#chat-pdf-link"), /ไม่มีต้นฉบับ/);
    assert.equal(await page.locator("iframe").count(), 0);
    await click("[data-upload-delete]:visible");
    await click("#delete-upload-confirm");
    await page.locator("[data-upload-delete]").first().waitFor({state:"detached"});
    for (const r of requests) {
      // The existing sample shell requests a Google Fonts stylesheet on load.
      // The route above blocks it before any network access.
      if (r.resourceType() === "stylesheet" && r.method() === "GET" &&
          r.url().startsWith("https://fonts.googleapis.com/css2?") && r.frame() === page.mainFrame()) continue;
      assert(r.url().startsWith(origin + "/") || r.url().startsWith("blob:null/"), r.url());
      assert(!r.postDataBuffer()?.includes("%PDF-"));
    }
    assert.deepEqual(errors, []);
    console.log("PASS cancel, timeout, rejected scripts/forms/external links, Thai JSON only, decline, discovery, per-question consent, page 3, reload, delete");
  } catch (e) {
    console.error(errors, await page.innerText("body"), await page.innerText("#upload-status"));
    throw e;
  } finally { await browser.close(); }
})().catch(e => {console.error(e); process.exitCode = 1;});
