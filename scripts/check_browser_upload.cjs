const assert = require("node:assert/strict");
const {chromium} = require(process.env.ASKSARN_PLAYWRIGHT_CORE || "playwright-core");

(async () => {
  const origin = process.argv[2];
  const requireInvite = process.argv[3] === "invite";
  const verifyWebFonts = process.env.ASKSARN_VERIFY_WEB_FONTS === "1";
  const browser = await chromium.launch({executablePath:process.env.ASKSARN_CHROMIUM});
  const page = await browser.newPage({ignoreHTTPSErrors:true});
  page.setDefaultTimeout(9000);
  const requests = [], errors = [];
  page.on("pageerror", e => errors.push(e.message));
  page.on("request", r => requests.push(r));
  function fontRequest(r) {
    return r.method() === "GET" && r.frame() === page.mainFrame() && (
      (r.resourceType() === "stylesheet" && r.url().startsWith("https://fonts.googleapis.com/css2?")) ||
      (r.resourceType() === "font" && r.url().startsWith("https://fonts.gstatic.com/s/")));
  }
  await page.route("**/*", route => route.request().url().startsWith(origin + "/") ||
    (verifyWebFonts && fontRequest(route.request())) ? route.continue() : route.abort());
  const uploads = () => requests.filter(r => r.method() === "POST" && r.url().endsWith("/document"));
  const asks = () => requests.filter(r => r.url().includes("/ask/"));
  const click = selector => page.locator(selector).click();
  const viewer = page.locator(".pdf-viewer");
  const canvas = page.frameLocator(".pdf-viewer iframe").locator("canvas");
  const navigation = viewer.locator("form");
  async function rendered(pageNumber) {
    await page.frameLocator(".pdf-viewer iframe").locator(`canvas[data-page="${pageNumber}"]`).waitFor();
    await viewer.locator(".pdf-page[data-rendered]").waitFor();
    assert(await canvas.isVisible());
  }
  async function checkTypography(selector) {
    const target = page.locator(selector);
    assert.match(await target.evaluate(el => getComputedStyle(el).fontFamily), /Plus Jakarta Sans.*IBM Plex Sans Thai/);
    if (!verifyWebFonts) return;
    await target.evaluate(async el => {
      for (const [lang, text, face] of [["en", "Open PDF", "Plus Jakarta Sans"], ["th", "เปิดเอกสาร", "IBM Plex Sans Thai"]]) {
        const probe = document.createElement("span");
        probe.id = "font-probe-" + lang;
        probe.textContent = text;
        el.append(probe);
        const weight = getComputedStyle(probe).fontWeight;
        if (!(await document.fonts.load(`${weight} 16px "${face}"`, text)).length) throw Error("Missing " + face);
      }
      await document.fonts.ready;
    });
    const cdp = await page.context().newCDPSession(page);
    try {
      await cdp.send("DOM.enable");
      await cdp.send("CSS.enable");
      const {root} = await cdp.send("DOM.getDocument");
      for (const [lang, expected] of [["en", /Plus Jakarta Sans/i], ["th", /IBM Plex Sans Thai/i]]) {
        const {nodeId} = await cdp.send("DOM.querySelector", {nodeId:root.nodeId, selector:"#font-probe-" + lang});
        const {fonts} = await cdp.send("CSS.getPlatformFontsForNode", {nodeId});
        assert(fonts.some(f => f.isCustomFont && f.glyphCount > 0 && expected.test(f.familyName)), JSON.stringify(fonts));
      }
    } finally {
      await cdp.detach();
      await page.locator('[id^="font-probe-"]').evaluateAll(els => els.forEach(el => el.remove()));
    }
  }
  async function submit(path = "fixtures/pdf-local-thai-three-page.pdf") {
    const input = page.locator("#upload-file:enabled");
    await input.setInputFiles(path);
    await click("#upload-submit");
  }
  try {
    await page.goto(origin + "/upload-beta");
    await page.locator("#upload-dialog").waitFor();
    if (requireInvite) {
      await page.fill("#invite-code", "wrong");
      await click("#invite-form button");
      await page.locator('#upload-status[data-error="true"]').waitFor();
      assert(!(await page.locator("#upload-form").isVisible()));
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
      for (const path of process.argv.slice(4)) {
        await submit(path);
        await page.locator('#upload-status[data-error="true"]').waitFor();
        assert.equal(uploads().length, 0);
        assert.equal(await page.locator("iframe").count(), 0);
      }
    } else {
      assert(!(await page.locator("#invite-form").isVisible()));
      await page.locator("#upload-form").waitFor();
      const sessions = requests.filter(r => r.method() === "POST" && r.url().endsWith("/session"));
      assert.deepEqual(sessions.map(r => r.postDataJSON()), [{}]);
    }
    await checkTypography("#upload-title");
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
    const answerWithoutConsent = await page.evaluate(async () => {
      const {document: doc} = await fetch("/upload-beta/document").then(r => r.json());
      const r = await fetch("/upload-beta/ask/" + doc.id, {method:"POST",
        headers:{"X-AskSarn":"beta", "Content-Type":"application/json"},
        body:JSON.stringify({question:"ถามอะไรได้บ้าง?", revision:doc.revision})});
      return r.status;
    });
    assert.equal(answerWithoutConsent, 422);
    assert.equal(asks().length, 1);

    await checkTypography("#chat-pdf-link");
    await click("#chat-pdf-link");
    await rendered(1);
    await checkTypography("#local-pdf-title");
    assert(await navigation.locator("[data-previous]").isDisabled());
    await navigation.locator("[data-next]").click();
    await rendered(2);
    const pageNumber = navigation.locator("input");
    await pageNumber.fill("4");
    await pageNumber.press("Enter");
    assert(!(await pageNumber.evaluate(el => el.validity.valid)));
    assert.equal(await canvas.getAttribute("data-page"), "2");
    await pageNumber.fill("3");
    await pageNumber.press("Enter");
    await rendered(3);
    assert(await navigation.locator("[data-next]").isDisabled());
    await navigation.locator("[data-previous]").click();
    await rendered(2);
    await viewer.locator("[data-close]").click();

    await click("[data-discover-upload]");
    await checkTypography("#gemini-consent-title");
    await click("#gemini-consent-cancel");
    assert.equal(asks().length, 1);
    await click("[data-discover-upload]");
    await click("#gemini-consent-confirm");
    const retryCount = requireInvite ? 0 : 1;
    if (!requireInvite) {
      const notice = page.locator(".status-card[role=status]:has(.retry-btn)");
      await notice.waitFor();
      assert.match(await notice.innerText(), /คำถามแนะนำ/);
      assert.match(await page.innerText(".answer-text"), /ราเม็งโชยุ/);
      assert.match(await page.innerText(".source-link:visible"), /หน้า 3/);
      assert.equal(await page.locator(".discovery-item").count(), 0);
      assert.equal(asks().length, 2);
      await page.fill("#question", "ร่างคำถาม");
      await notice.locator("button").click();
      await notice.waitFor({state:"detached"});
      assert.equal(await page.inputValue("#question"), "ร่างคำถาม");
    }
    await page.locator(".discovery-item").waitFor();
    assert.match(await page.innerText(".discovery-item"), /ทำราเม็งโชยุอย่างไร/);
    await click(".source-link:visible");
    await rendered(3);
    assert(!(await navigation.isVisible()));
    assert.equal(await viewer.locator('[role="status"]').textContent(), "หน้า 3");
    await viewer.locator("[data-close]").click();
    await page.fill("#question", "ราเม็งโชยุทำอย่างไร");
    await click("#send-btn");
    await page.locator(".source-link").nth(1).waitFor();
    assert.match(await page.locator(".source-link").nth(1).innerText(), /หน้า 3/);
    assert(!(await page.locator("#gemini-consent-dialog").isVisible()));
    assert.equal(asks().length, 3 + retryCount);
    assert.equal(asks()[1].postDataJSON().cloud_consent, true);
    assert(!("cloud_consent" in asks()[2].postDataJSON()));
    const responses = await page.locator(".source-excerpts").allTextContents();
    assert.equal(responses.length, 2);
    assert(responses.every(t => t.includes(payload.pages[2].slice(0, 40))));
    await page.reload();
    await click("[data-upload-list] [data-doc]:visible");
    assert.match(await page.innerText("#chat-pdf-link"), /ไม่มีต้นฉบับ/);
    assert.equal(await page.locator("iframe").count(), 0);
    await page.fill("#question", "ถามอะไรได้บ้าง?");
    await click("#send-btn");
    await page.locator(".source-excerpts").first().waitFor({state:"attached"});
    assert.equal(asks().length, 4 + retryCount);
    assert(asks().slice(2).every(r => !("cloud_consent" in r.postDataJSON())));
    await click("[data-upload-delete]:visible");
    await checkTypography("#delete-upload-title");
    await click("#delete-upload-confirm");
    await page.locator("[data-upload-delete]").first().waitFor({state:"detached"});
    await click("[data-upload-open]:visible");
    if (requireInvite) await page.setViewportSize({width:390, height:844});
    await submit();
    await page.locator("#upload-dialog").waitFor({state:"hidden"});
    await click("#chat-pdf-link");
    await rendered(1);
    await viewer.locator("[data-close]").click();
    await click("[data-discover-upload]");
    await page.locator("#gemini-consent-dialog").waitFor();
    await click("#gemini-consent-cancel");
    assert.equal(asks().length, 4 + retryCount);
    if (requireInvite) await page.setViewportSize({width:1280, height:720});
    await click("[data-upload-delete]:visible");
    await click("#delete-upload-confirm");
    await page.locator("iframe").waitFor({state:"detached"});
    await page.context().clearCookies({name:"asksarn_beta"});
    await click("[data-upload-open]:visible");
    if (requireInvite) {
      await page.fill("#invite-code", "offline-code");
      await click("#invite-form button");
    } else {
      await page.locator("#upload-form").waitFor();
      assert(!(await page.locator("#invite-form").isVisible()));
    }
    await submit();
    await page.locator("#upload-dialog").waitFor({state:"hidden"});
    await click("[data-discover-upload]");
    await page.locator("#gemini-consent-dialog").waitFor();
    await click("#gemini-consent-cancel");
    assert.equal(asks().length, 4 + retryCount);
    // Hold a partial response until a replacement with identical bytes is active.
    let release;
    const held = new Promise(resolve => { release = resolve; });
    await page.route("**/upload-beta/ask/*", async route => {
      await held;
      await route.fulfill({json:{status:"answered", discovery_status:"partial",
        suggestions:[], answer:"stale partial answer", evidence:[]}});
    }, {times:1});
    const pending = page.waitForRequest(r => r.url().includes("/ask/"));
    await click("[data-discover-upload]");
    await click("#gemini-consent-confirm");
    await pending;
    await click("[data-upload-delete]:visible");
    await click("#delete-upload-confirm");
    await page.locator("iframe").waitFor({state:"detached"});
    await click("[data-upload-open]:visible");
    await submit();
    await page.locator("#upload-dialog").waitFor({state:"hidden"});
    release();
    await page.locator("[data-discover-upload]:enabled").waitFor();
    assert.equal(await page.locator(".turn, .discovery-item").count(), 0);
    await click("[data-discover-upload]");
    await click("#gemini-consent-cancel");
    assert.equal(asks().length, 5 + retryCount);
    for (const r of requests) {
      if (fontRequest(r)) continue;
      assert(r.url().startsWith(origin + "/") || r.url().startsWith("blob:null/"), r.url());
      assert(!r.postDataBuffer()?.includes("%PDF-"));
    }
    assert.deepEqual(errors, []);
    console.log(`PASS ${requireInvite ? "invite" : "anonymous"}: JSON only, full viewer 1–3, page-only citations, consent once, reload and replacement`);
    if (verifyWebFonts) console.log("PASS Chromium rendered Plus Jakarta Sans and IBM Plex Sans Thai in chat and upload dialogs");
  } catch (e) {
    console.error(errors, await page.innerText("body"), await page.innerText("#upload-status"));
    throw e;
  } finally { await browser.close(); }
})().catch(e => {console.error(e); process.exitCode = 1;});
