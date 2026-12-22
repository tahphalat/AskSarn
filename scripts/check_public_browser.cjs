// Requires playwright-core and a running local AskSarn server with Gemini off.
const assert = require("node:assert/strict");
const { chromium } = require(process.env.ASKSARN_PLAYWRIGHT_CORE || "playwright-core");

async function check(browser, width, height) {
  const page = await browser.newPage({ viewport: { width, height }, isMobile: width < 500, hasTouch: width < 500 });
  const base = process.env.ASKSARN_DEMO_URL || "http://127.0.0.1:19375";
  const question = page.locator("#question");
  const send = page.getByRole("button", { name: "ส่งคำถาม", exact: true });
  const training = page.locator('[data-doc="training"]:visible');
  const travel = page.locator('[data-doc="travel"]:visible');
  const posts = [];
  page.on("request", request => {
    if (request.method() === "POST" && request.url().endsWith("/search")) posts.push(request.postDataJSON());
  });
  await page.goto(base, { waitUntil: "domcontentloaded" });
  async function visibleSend() {
    const box = await send.boundingBox();
    assert(box && box.y >= 0 && box.y + box.height <= height);
    assert(await send.evaluate(element => {
      const { x, y, width, height } = element.getBoundingClientRect();
      return element.contains(document.elementFromPoint(x + width / 2, y + height / 2));
    }));
  }
  async function submit(text) {
    await question.fill(text);
    assert(await send.isEnabled());
    await visibleSend();
    await send.click();
    await page.locator(".turn").last().locator(".answer-card").waitFor();
  }
  async function pdfLink(locator, scope, pageNumber) {
    const href = await locator.getAttribute("href");
    assert.match(href, new RegExp(`^/documents/${scope}/[0-9a-f]{64}#page=${pageNumber}$`));
    const response = await page.request.get(new URL(href, base).href);
    assert.equal(response.status(), 200);
    assert.equal(response.headers()["content-type"], "application/pdf");
  }
  await page.locator('[data-doc="japanese-cookbook"][aria-checked="true"]:visible').waitFor();
  assert(await send.isDisabled());
  const empty = await page.locator(".empty-state").boundingBox();
  const conversation = await page.locator(".thread").boundingBox();
  assert(Math.abs(empty.y + empty.height / 2 - conversation.y - conversation.height / 2) <= 12, JSON.stringify({empty, conversation}));
  await visibleSend();
  await page.locator('[data-doc="japanese-cookbook"][aria-checked="true"]:visible').waitFor();
  const catalogRows = await (await page.request.get(base + "/documents")).json();
  for (const doc of catalogRows) {
    const row = page.locator(`[data-doc="${doc.id}"]:visible`);
    assert.equal(await row.locator(".doc-pages").innerText(), "PDF · " + doc.page_count + " หน้า");
    assert(await row.locator(doc.id === "japanese-cookbook" ? ".doc-check" : ".doc-chevron").isVisible());
  }
  assert.equal(await page.locator(".sidebar-title").textContent(), "เลือกเอกสาร");
  assert.equal(await page.locator("[data-sample-label]:visible").count(), 0);
  assert.equal(await page.locator("[data-upload-open]:visible").count(), 0);
  const toggle = page.locator("#suggestions-toggle");
  assert.equal(await toggle.getAttribute("aria-expanded"), "true");
  assert((await toggle.boundingBox()).height >= 44);
  assert.equal(await page.locator(".suggestion-list").evaluate(el =>
    getComputedStyle(el).gridTemplateColumns.split(" ").length), width < 500 ? 1 : 2);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await page.locator('[data-doc="japanese-cookbook"]:visible').focus();
  await page.keyboard.press("ArrowRight");
  assert.equal(await page.locator('[data-doc="coffee-machine-manual"]:visible').getAttribute("aria-checked"), "true");
  assert(await page.locator('[data-doc="coffee-machine-manual"]:visible .doc-check').isVisible());
  await travel.click();
  await submit("ยื่นคำขอเบิกภายในกี่วัน");
  assert.equal(await toggle.getAttribute("aria-expanded"), "false");
  const firstResponse = page.locator(".turn").first().locator(".response");
  assert.match(await firstResponse.innerText(), /30 วัน[\s\S]*หลักฐานจากเอกสาร/);
  await pdfLink(firstResponse.locator('a[href$="#page=2"]').first(), "travel", 2);

  await question.fill("travel draft");
  await training.click();
  assert.equal(await page.locator(".turn").count(), 0);
  assert(await page.locator(".empty-state").isVisible());
  assert.equal(await question.inputValue(), "");
  const original = page.locator("#chat-pdf-link");
  await pdfLink(original, "training", 1);
  assert.equal(await toggle.getAttribute("aria-expanded"), "true");
  await toggle.focus();
  await page.keyboard.press("Space");
  assert.equal(await toggle.getAttribute("aria-expanded"), "false");
  await page.keyboard.press("Enter");
  assert.equal(await toggle.getAttribute("aria-expanded"), "true");
  await page.locator(".suggestion-chip").first().click();
  assert((await question.inputValue()).length > 0);
  assert(await question.evaluate(el => el === document.activeElement));
  assert.equal(posts.length, 1);
  const edited = "ต้องแนบเอกสารอะไรพร้อมคำขอเบิกค่าเดินทางไปอบรม";
  let release;
  const paused = new Promise(resolve => { release = resolve; });
  const scoped = "**/search";
  const delay = async route => {
    await paused;
    await route.continue();
  };
  await page.route(scoped, delay);
  await question.fill(edited);
  await send.click();
  await page.locator(".loading").last().waitFor();
  assert(await send.isDisabled());
  await question.press("Enter");
  await travel.click();
  assert.equal(await toggle.getAttribute("aria-expanded"), "false");
  await toggle.click();
  assert.equal(await question.inputValue(), "travel draft");
  assert.equal(await page.locator(".turn").count(), 1);
  await question.fill("travel updated draft");
  release();
  await page.waitForFunction(() => document.querySelector("#chat-pending").textContent === "");
  assert.equal(await question.inputValue(), "travel updated draft");
  assert.equal(await page.locator(".turn").count(), 1);
  await training.click();
  assert.equal(await toggle.getAttribute("aria-expanded"), "false");
  assert.equal(await question.inputValue(), "");
  const secondResponse = page.locator(".turn").last().locator(".response");
  await secondResponse.locator(".answer-card").waitFor();
  assert.deepEqual(posts.slice(1), [{ question: edited, scope: "training" }]);
  await pdfLink(secondResponse.locator('a[href$="#page=2"]').first(), "training", 2);
  const evidence = secondResponse.locator(".evidence");
  const more = evidence.getByRole("button", { name: "ดูหลักฐานเพิ่มเติม" });
  const sources = evidence.locator(".source-link:visible");
  const excerpts = evidence.locator(".source-excerpts");
  assert.equal(await sources.count(), 1);
  assert(await excerpts.isHidden());
  const sourceBox = await sources.first().boundingBox();
  const moreBox = await more.boundingBox();
  assert(sourceBox.height < 56);
  if (width < 500) {
    assert(moreBox.y >= sourceBox.y + sourceBox.height);
    assert(sourceBox.width > 300);
  } else {
    assert.equal(moreBox.y, sourceBox.y);
  }
  await more.click();
  assert(await excerpts.isVisible());
  assert.match(await excerpts.innerText(), /ยื่นคำขอเบิกค่าเดินทางไปอบรมภายใน 15 วัน/);
  assert((await sources.count()) > 1);
  await evidence.getByRole("button", { name: "ซ่อนหลักฐานเพิ่มเติม" }).click();
  assert(await excerpts.isHidden());
  assert.equal(await sources.count(), 1);
  await page.unroute(scoped, delay);
  await travel.click();
  assert.equal(await toggle.getAttribute("aria-expanded"), "true");
  assert.equal(await page.locator(".turn").count(), 1);
  assert.equal(await question.inputValue(), "travel updated draft");

  const fail = route => route.fulfill({ status: 503, json: { detail: "บริการไม่พร้อม" } });
  await page.route(scoped, fail);
  const draft = "ยื่นคำขอเบิกภายในกี่วัน";
  await question.fill(draft);
  await send.click();
  await page.getByRole("alert").waitFor();
  assert.equal(await question.inputValue(), draft);
  await page.unroute(scoped, fail);
  await training.click();
  assert.equal(await page.locator(".turn").count(), 1);
  await travel.click();
  await page.getByRole("button", { name: "ลองอีกครั้ง" }).click();
  await page.locator(".turn").last().locator(".answer-card").waitFor();
  assert.equal(await page.locator(".turn").count(), 2);
  await question.fill("รหัสไวไฟอะไร");
  await send.click();
  await page.locator(".turn").last().locator(".insufficient").waitFor();
  for (let index = 0; index < 5; index++) await submit(draft);
  const thread = page.locator(".thread");
  assert(await thread.evaluate(element => element.scrollHeight > element.clientHeight));
  await thread.evaluate(element => { element.scrollTop = 80; });
  const savedScroll = await thread.evaluate(element => element.scrollTop);
  await training.click();
  await travel.click();
  assert.equal(await thread.evaluate(element => element.scrollTop), savedScroll);
  await thread.evaluate(element => { element.scrollTop = 0; });
  await visibleSend();
  for (const scope of ["japanese-cookbook", "coffee-machine-manual", "annual-financial-report"]) {
    await page.locator(`[data-doc="${scope}"]:visible`).click();
    await pdfLink(original, scope, 1);
    const catalog = await (await page.request.get(base + "/documents")).json();
    const doc = catalog.find(item => item.id === scope);
    await submit("เอกสารนี้ถามอะไรได้บ้าง");
    const discovery = page.locator(".turn").last().locator(".response");
    assert.equal(await discovery.locator(".section-label").innerText(), "คำถามแนะนำ");
    for (const item of doc.discovery) {
      assert((await discovery.locator(".answer-text").innerText()).includes(item.question));
      await pdfLink(discovery.locator(`a[href$="#page=${item.page}"]`).first(), scope, item.page);
    }
    if (await toggle.getAttribute("aria-expanded") === "false") await toggle.click();
    const suggestion = await page.locator(".suggestion-chip").first().innerText();
    await submit(suggestion);
    const links = page.locator(".turn").last().locator('.response a[href*="#page="]');
    assert(await links.count());
    for (const link of await links.all()) {
      assert.match(await link.getAttribute("href"), new RegExp(`^/documents/${scope}/[0-9a-f]{64}#page=[0-9]+$`));
    }
    if (await toggle.getAttribute("aria-expanded") === "false") await toggle.click();
    const discovered = page.locator(".discovery-item").first();
    if (await discovered.count()) {
      const source = discovered.locator(".discovery-source");
      const href = await source.getAttribute("href");
      assert(await source.getAttribute("title"));
      await pdfLink(source, scope, Number(href.split("#page=")[1]));
      const suggested = discovered.locator(".suggestion-chip");
      const text = await suggested.innerText();
      await suggested.click();
      assert.equal(await question.inputValue(), text);
      const request = page.waitForRequest(r => r.method() === "POST" && r.url().endsWith("/search"));
      await send.click();
      assert.deepEqual((await request).postDataJSON(), {question: text, scope});
      await page.locator(".turn").last().locator(".answer-card, .insufficient").waitFor();
    }
  }
  if (width < 500) {
    await page.setViewportSize({ width, height: 400 });
    await page.route("**/config", route => route.fulfill({json: {public_gemini: true}}));
    await page.reload();
    await page.locator("#mode-notice").waitFor();
    await toggle.waitFor();
    await question.focus();
    assert.equal(await toggle.getAttribute("aria-expanded"), "true");
    const box = await send.boundingBox();
    assert(box && box.y >= 0 && box.y + box.height <= 400);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  }
  await page.close();
  console.log(`${width}×${height}: passed`);
}

async function checkPageCountFallback(browser) {
  const page = await browser.newPage({viewport: {width: 1280, height: 720}});
  const base = process.env.ASKSARN_DEMO_URL || "http://127.0.0.1:19375";
  const docs = await (await page.request.get(base + "/documents")).json();
  const expected = docs.map((doc, index) => {
    const count = doc.page_count;
    if (index === 0) {
      delete doc.page_count; // A server using the older pages field.
      return `PDF · ${count} หน้า`;
    }
    delete doc.pages;
    if (index === 1) delete doc.page_count;
    if (index === 2) doc.page_count = null;
    if (index === 3) doc.page_count = "unknown";
    if (index === 4) doc.page_count = 0;
    return "PDF";
  });
  await page.route("**/documents", route => route.fulfill({json: docs}));
  await page.goto(base);
  await page.locator(".doc-card").first().waitFor();
  assert.deepEqual(await page.locator(".doc-card .doc-pages").allTextContents(), expected);
  assert.deepEqual(await page.locator(".mob-doc .doc-pages").allTextContents(), expected);
  await page.close();
  console.log("Document page count fallback: passed");
}

async function checkGeminiIsolation(browser) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  const base = process.env.ASKSARN_DEMO_URL || "http://127.0.0.1:19375";
  const select = scope => page.locator(`[data-doc="${scope}"]:visible`).click();
  const input = page.locator("#question");
  const send = page.locator("#send-btn");
  const turns = page.locator(".turn");
  const catalog = await (await page.request.get(base + "/documents")).json();
  const travel = catalog.find(doc => doc.id === "travel");
  const requests = [];
  let release;
  let wait = new Promise(resolve => { release = resolve; });
  let fail = false;
  await page.route("**/config", route => route.fulfill({ json: { public_gemini: true } }));
  await page.route("**/ask", async route => {
    requests.push(route.request().postDataJSON());
    await wait;
    if (fail) {
      await route.fulfill({ status: 503, json: { detail: "Gemini unavailable" } });
      return;
    }
    await route.fulfill({ json: {
      mode: "gemini", status: "answered", answer: "ภายใน 30 วัน",
      evidence: [{ document_id: "travel", filename: travel.filename, page: 2,
                   url: travel.url + "#page=2", excerpt: "ภายใน 30 วัน" }]
    } });
  });
  await page.goto(base);
  await select("travel");
  await input.fill("ยื่นคำขอเบิกภายในกี่วัน");
  await send.click();
  await page.locator(".loading").waitFor();
  await select("training");
  await input.fill("ร่างคำถามอบรม");
  assert.equal(await turns.count(), 0);
  assert(await send.isDisabled());
  release();
  await page.waitForFunction(() => document.querySelector("#chat-pending").textContent === "");
  assert.equal(await input.inputValue(), "ร่างคำถามอบรม");
  assert.equal(await turns.count(), 0);
  await select("travel");
  await turns.last().locator(".answer-card").waitFor();
  assert.match(await turns.last().innerText(), /30 วัน/);
  assert.equal(await input.inputValue(), "");
  fail = true;
  wait = new Promise(resolve => { release = resolve; });
  await input.fill("คำถามเดิมอีกครั้ง");
  await send.click();
  await page.locator(".loading").waitFor();
  await select("training");
  release();
  await page.waitForFunction(() => document.querySelector("#chat-pending").textContent === "");
  assert.equal(await turns.count(), 0);
  assert.equal(await input.inputValue(), "ร่างคำถามอบรม");
  await select("travel");
  await turns.last().getByRole("alert").waitFor();
  fail = false;
  await turns.last().getByRole("button", { name: "ลองอีกครั้ง" }).click();
  await turns.last().locator(".answer-card").waitFor();
  assert.equal(await turns.count(), 2);
  assert.deepEqual(requests.map(item => item.scope), ["travel", "travel", "travel"]);
  await page.close();
  console.log("Mocked Gemini isolation: passed");
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.ASKSARN_CHROMIUM, args: ["--no-sandbox"] });
  try {
    await check(browser, 1280, 720);
    await check(browser, 390, 667);
    await checkGeminiIsolation(browser);
    await checkPageCountFallback(browser);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
