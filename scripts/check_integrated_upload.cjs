const assert = require("node:assert/strict");
const {chromium} = require(process.env.ASKSARN_PLAYWRIGHT_CORE || "playwright-core");
(async () => {
  const browser = await chromium.launch({executablePath: process.env.ASKSARN_CHROMIUM, args:["--no-sandbox"]});
  const base = process.env.ASKSARN_DEMO_URL;
  try {
    for (const viewport of [{width:1280,height:720},{width:390,height:667}]) {
      const page = await browser.newPage({viewport});
      page.on("dialog", dialog => dialog.accept());
      await page.goto(base);
      await page.locator("[data-upload-open]:visible").click();
      await page.locator("#upload-code").fill(process.env.ASKSARN_UPLOAD_TEST_CODE);
      await page.locator("#upload-login button").click();
      await page.locator("#upload-file").setInputFiles("fixtures/training.pdf");
      await page.locator("#upload-form button").click();
      await page.locator('[data-doc^="upload:"][aria-checked="true"]:visible').waitFor();
      const row = page.locator('[data-doc^="upload:"]:visible');
      assert.match(await row.innerText(), /training.pdf[\s\S]*PDF · 2 หน้า/);
      const href = await page.locator("#chat-pdf-link").getAttribute("href");
      const response = await page.request.get(base + href.split("#")[0]);
      assert.equal(response.status(), 200);
      assert.match(response.headers()["content-disposition"], /attachment/);
      await page.locator("#question").fill("draft private");
      await page.locator('[data-doc="travel"]:visible').click();
      await row.click();
      assert.equal(await page.locator("#question").inputValue(), "draft private");
      await page.route("**/upload-beta/ask/*", route => route.fulfill({json:{status:"answered",answer:"ทดสอบ",evidence:[{page:1,quote:"ข้อความ",download:href.split("#")[0]}]}}));
      await page.locator("#send-btn").click();
      await page.locator(".answer-card").waitFor();
      await page.locator('[data-doc="travel"]:visible').click();
      assert.equal(await page.locator(".turn").count(),0);
      await row.click();
      assert.equal(await page.locator(".turn").count(),1);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      if(process.env.ASKSARN_SCREENSHOT_DIR) await page.screenshot({path:require("path").join(process.env.ASKSARN_SCREENSHOT_DIR,"upload-"+viewport.width+".png")});
      await page.unroute("**/upload-beta/ask/*");
      let release;
      const paused = new Promise(resolve => { release = resolve; });
      await page.route("**/upload-beta/ask/*", async route => {
        await paused;
        await route.fulfill({json:{status:"answered",answer:"stale answer",evidence:[]}});
      });
      await page.locator("#question").fill("pending private question");
      await page.locator("#send-btn").click();
      await page.locator(".loading").waitFor();
      await page.locator("#upload-remove").click();
      await row.waitFor({state:"detached"});
      release();
      await page.waitForFunction(() => document.querySelector("#chat-pending").textContent === "");
      assert.equal(await page.getByText("stale answer").count(),0);
      assert.equal((await page.request.get(base+href.split("#")[0])).status(),404);
      assert.equal(await page.locator(".turn").count(),0);
      await page.close();
      console.log(viewport.width+" integrated upload passed");
    }
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
