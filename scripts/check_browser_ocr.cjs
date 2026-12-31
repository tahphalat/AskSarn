const {chromium} = require(process.env.ASKSARN_PLAYWRIGHT_CORE || "playwright-core");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

(async () => {
  const [, , origin, six, input, out] = process.argv;
  const browser = await chromium.launch({executablePath:process.env.ASKSARN_CHROMIUM});
  const page = await browser.newPage({ignoreHTTPSErrors:true});
  page.setDefaultTimeout(20000);
  const requests = [], errors = [];
  page.on("pageerror", e => errors.push(e.message));
  if (input) await page.addInitScript(() => {
    const send = window.fetch;
    window.fetch = (url, opts) => {
      if (opts?.method === "POST" && url === "/upload-beta/document")
        return Promise.reject(Error("Blind capture never indexes pages"));
      return send(url, opts);
    };
  });
  page.on("request", r => requests.push(r));
  const posts = () => requests.filter(r=>r.method()!=="GET" && !r.url().endsWith("/session"));
  const click = selector => page.locator(selector).click();
  const panel = page.locator(".ocr-panel");
  await page.route("**/*", route => {
    const r=route.request();
    if (!r.url().startsWith(origin+"/") || (input && r.method()!=="GET" && !r.url().endsWith("/session")))
      return route.abort();
    return route.continue();
  });
  async function submit(file) {
    await page.locator("#upload-file:enabled").setInputFiles(file);
    await click("#upload-submit");
  }
  try {
    await page.goto(origin+"/upload-beta");
    await page.fill("#invite-code","offline-code");
    await click("#invite-form button");
    const reopen = async () => {
      await click("[data-upload-open]:visible");
      await page.locator("#upload-file:enabled").waitFor({state:"attached"});
    };
    const remove = async () => {
      await click("[data-upload-delete]:visible");
      await click("#delete-upload-confirm");
      await page.locator("[data-upload-delete]").first().waitFor({state:"detached"});
      assert.equal(await page.locator("iframe").count(),0);
    };
    const cancel = async () => {
      await click(".reviewing [data-close]");
      await page.locator("iframe").first().waitFor({state:"detached"});
      await click("#upload-cancel");
    };
    const pick = async n => click('[data-pages] input[value="' + n + '"]');
    const field = page.locator("[data-text]");
    if (input) {
      // Capture through the same UI as a real upload. Never index blind data.
      const files = fs.readdirSync(input).filter(name=>/\.pdf$/i.test(name)).sort();
      assert(files.length);
      const fd = fs.openSync(out,"wx",0o600);
      try {
        for (const file of files) {
          const record = {file, pages:[]};
          await submit(path.join(input,file));
          await page.locator(".ocr-panel:visible, #upload-status[data-error=true], [data-upload-delete]:visible").first().waitFor({timeout:40000});
          if (await panel.isVisible()) {
            const choices = await page.locator("[data-pages] input").evaluateAll(xs=>xs.map(x=>Number(x.value)));
            record.candidates = choices;
            for (const n of choices.slice(0,5)) await pick(n);
            const started = Date.now();
            await click("[data-start]");
            for (;;) {
              await page.locator("[data-text]:visible, [data-finish]:visible, #upload-status[data-error=true]").first().waitFor({timeout:70000});
              record.firstReviewMs ??= Date.now() - started;
              if (!(await field.isVisible())) break;
              const row = await field.evaluate(x=>({page:+x.dataset.page,confidence:+x.dataset.confidence,text:x.value}));
              record.pages.push(row);
              await click("[data-skip]");
              await page.waitForFunction(n=>document.querySelector("[data-edit]")?.hidden ||
                Number(document.querySelector("[data-text]")?.dataset.page)!==n,row.page);
            }
            if (await panel.isVisible()) {
              record.summary = await page.innerText("[data-summary]");
              await cancel();
            } else record.error = "OCR failed";
          } else record.error = "No candidates or extraction failed";
          fs.writeSync(fd, JSON.stringify(record)+"\n");
          if (await page.locator("#upload-dialog").isVisible()) await click("#upload-cancel");
          if (file !== files.at(-1)) await reopen();
        }
      } finally { fs.closeSync(fd); }
      assert.equal(posts().length,0);
      return;
    }

    const mixed = "fixtures/ocr-dev/mixed.pdf", scan = "fixtures/ocr-dev/scan.pdf";
    const assets = () => requests.filter(r=>r.url().includes("/ocr-local/"));
    await submit("fixtures/pdf-local-thai-three-page.pdf");
    await page.locator("#upload-dialog").waitFor({state:"hidden"});
    assert.equal(assets().length,0);
    assert.deepEqual(Object.keys(posts()[0].postDataJSON()).sort(),["name","pages"]);
    await remove();
    await reopen();
    await submit(mixed);
    await panel.waitFor();
    assert.deepEqual(await page.locator("[data-pages] input").evaluateAll(xs=>xs.map(x=>+x.value)),[3,4,5]);
    assert(!assets().some(r=>r.url().endsWith(".wasm")));
    await pick(3);
    await pick(5);
    const workerReady = page.waitForEvent("worker");
    await click("[data-start]");
    const worker = await workerReady;
    assert(worker.url().startsWith("blob:null/"));
    const frame = page.frames().find(f=>f.url().endsWith("/ocr-local/frame.html"));
    for (const context of [frame, worker]) {
      const blocked = await context.evaluate(async url=>{
        try { await fetch(url); return false; } catch { return self.origin === "null"; }
      }, origin+"/blocked-ocr-probe");
      assert(blocked);
    }
    assert(!requests.some(r=>r.url().includes("blocked-ocr-probe")));
    await field.waitFor();
    assert.equal(await field.getAttribute("data-page"),"3");
    assert.match(await field.inputValue(),/ราคา/);
    assert(await page.locator("[data-accept]").isDisabled());
    assert.equal(posts().length,2); // Previous native POST and DELETE only.
    const original = page.frameLocator(".reviewing iframe").locator('canvas[data-page="3"]');
    await original.waitFor();
    const corrected = JSON.parse(fs.readFileSync("fixtures/ocr-dev/mixed.json","utf8"))[2].text;
    await click("[data-confirm]");
    await field.fill(corrected);
    assert(await page.locator("[data-accept]").isDisabled());
    await click("[data-confirm]");
    await click("[data-accept]");
    await page.locator('[data-text][data-page="5"]').waitFor();
    assert(await page.locator("[data-confirm]").isDisabled());
    assert(await page.locator("[data-accept]").isDisabled());
    await click("[data-skip]");
    assert.match(await panel.innerText(),/ข้าม หน้า 4 · อ่านไม่ได้ หน้า 5/);
    assert.equal(posts().length,2);
    await click("[data-submit]");
    await page.locator("#upload-dialog").waitFor({state:"hidden"});
    assert.equal(posts().length,3);
    const data = posts()[2].postDataJSON();
    assert.deepEqual(data,{name:"mixed.pdf",sources:"NBOSF",pages:["เอกสารตัวอย่าง","",corrected,"",""]});
    assert.match(await page.innerText("#source-note"),/OCR.*ข้าม หน้า 4 · อ่านไม่ได้ หน้า 5/);
    await click("[data-discover-upload]");
    await click("#gemini-consent-cancel");
    assert.equal(posts().length,3);
    await click("[data-discover-upload]");
    const answer = page.waitForResponse(r=>r.url().includes("/ask/"));
    await click("#gemini-consent-confirm");
    const result = await (await answer).json();
    assert.equal(result.evidence[0].source,"O");
    assert.equal(result.suggestions[0].source,"O");
    assert.equal(result.evidence[0].page,3);
    assert(corrected.includes(result.evidence[0].quote));
    await page.locator(".source-link:visible").waitFor();
    assert.match(await page.innerText(".source-link:visible"),/หน้า 3 · OCR/);
    await click(".source-link:visible");
    await page.frameLocator(".pdf-viewer iframe").locator('canvas[data-page="3"]').waitFor();
    assert(!await page.locator(".pdf-viewer form").isVisible());
    await click(".pdf-viewer [data-close]");
    const ordinary = page.waitForResponse(r=>r.url().includes("/ask/"));
    await page.fill("#question", "รายงานการจัดส่งสินค้ากำหนดส่งวันไหน");
    await click("#send-btn");
    const reply = await (await ordinary).json();
    assert.equal(reply.evidence[0].source, "O");
    assert.equal(reply.evidence[0].page, 3);
    assert(corrected.includes(reply.evidence[0].quote));
    await page.locator(".source-link").nth(1).waitFor();
    assert.match(await page.locator(".source-link").nth(1).innerText(), /หน้า 3 · OCR/);
    await page.reload();
    await click("[data-upload-list] [data-doc]:visible");
    assert.match(await page.innerText("#source-note"),/OCR/);
    assert.match(await page.innerText("#chat-pdf-link"),/ไม่มีต้นฉบับ/);
    await remove();
    await reopen();

    // Cancel a real scan, then check integrity failure and a silent frame.
    const count = posts().length;
    await submit(path.join(path.dirname(six),"oversized.pdf"));
    await page.locator('#upload-status[data-error="true"]').waitFor();
    assert.equal(await page.locator("iframe").count(),0);
    await page.setViewportSize({width:390,height:844});
    await submit(scan);
    await panel.waitFor();
    assert(await page.locator("[data-pages] input").isDisabled());
    await cancel();
    await page.setViewportSize({width:1280,height:800});
    await reopen();
    await submit(six);
    for (let i=1; i<=5; i++) await pick(i);
    assert(await page.locator('[data-pages] input[value="6"]').isDisabled());
    await cancel();
    await reopen();
    await submit(scan);
    await pick(1);
    const loaded = page.waitForRequest(r=>r.url().endsWith("/tha.traineddata"));
    await click("[data-start]");
    await loaded;
    await cancel();
    await reopen();
    for (const [url,body] of [["**/tha.traineddata","damaged"],["**/ocr-local/frame.html","<html></html>"]]) {
      await page.route(url,r=>r.fulfill({body,contentType:"text/html"}));
      await submit(scan);
      await pick(1);
      await click("[data-start]");
      await page.locator('#upload-status[data-error="true"]').waitFor();
      await page.locator("iframe").first().waitFor({state:"detached"});
      assert.equal(posts().length,count);
      await page.unroute(url);
    }
    await submit(scan);
    await pick(1);
    await click("[data-start]");
    await field.waitFor();
    await click("[data-skip]");
    assert(await page.locator("[data-submit]").isDisabled());
    await page.evaluate(()=>{
      const now = Date.now;
      Date.now = () => now()+901000;
      document.dispatchEvent(new Event("visibilitychange"));
      Date.now = now;
    });
    await page.locator("iframe").first().waitFor({state:"detached"});
    await page.locator("#invite-code").waitFor();
    assert.equal(posts().length,count);
    for (const request of requests) {
      if(request.url().startsWith("https://fonts.googleapis.com/") && request.resourceType()==="stylesheet") continue;
      assert(request.url().startsWith(origin+"/") || request.url().startsWith("blob:null/"),request.url());
      if (request.method()==="POST") {
        assert.equal(request.headers()["content-type"],"application/json");
        assert(!request.postDataBuffer().includes("%PDF-"));
        assert(!request.postData().includes("data:image"));
      }
    }
    assert.deepEqual(errors,[]);
    console.log("PASS native lazy loading, mixed OCR, physical blank, correction, disclosure, consent, citation, reload, cancel, integrity, timeout, skip, page cap, opaque frame/worker network denial and expiry");
  } catch(e) {
    if(!input)console.error(errors, await page.innerText("#upload-status"), await page.locator(".pdf-viewer [role=status]").allTextContents());
    throw e;
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
