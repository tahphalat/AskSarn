// Run against a local beta-enabled server with ASKSARN_UPLOAD_TEST_CODE set.
const assert = require("node:assert/strict");
const { chromium } = require(process.env.ASKSARN_PLAYWRIGHT_CORE || "playwright-core");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.ASKSARN_CHROMIUM, args: ["--no-sandbox"]
  });
  const base = process.env.ASKSARN_DEMO_URL || "http://127.0.0.1:19376";
  try {
    for (const viewport of [{width: 1280, height: 720}, {width: 390, height: 667}]) {
      const context = await browser.newContext({viewport});
      const other = await browser.newContext({viewport});
      const page = await context.newPage();
      const second = await other.newPage();
      for (const tab of [page, second]) {
        await tab.goto(base + "/upload-beta");
        await tab.locator("#code").fill(process.env.ASKSARN_UPLOAD_TEST_CODE);
        await tab.locator("#login button").click();
        await tab.locator("#workspace").waitFor({state: "visible"});
      }
      await page.locator("#file").setInputFiles("new_documents/japanese-cookbook.pdf");
      await page.locator("#upload button").click();
      await page.locator("#document").waitFor({state: "visible"});
      const href = await page.locator("#download").getAttribute("href");
      assert.equal((await other.request.get(base + href)).status(), 404);
      const response = await context.request.get(base + href);
      assert.equal(response.status(), 200);
      assert.match(response.headers()["content-disposition"], /attachment/);
      await page.locator("#question").fill("พุดดิ้งมัทฉะแช่เย็นกี่ชั่วโมง");
      await page.locator("#consent").check();
      await page.locator("#remove").click();
      await page.locator("#document").waitFor({state: "hidden"});
      assert.equal((await context.request.get(base + href)).status(), 404);
      await context.close();
      await other.close();
      console.log(viewport.width + "x" + viewport.height + " upload lifecycle passed");
    }
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
