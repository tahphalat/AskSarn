const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const {chromium} = require(process.env.ASKSARN_PLAYWRIGHT_CORE || "playwright-core");

const assets = path.resolve(__dirname, "../pdf-local");
const files = new Set(["frame.html", "frame.mjs", "pdf.min.mjs", "pdf.worker.classic.js"]);
const requests = [];
const server = http.createServer((req, res) => {
  requests.push([req.method, req.url]);
  if (req.url === "/") {
    res.setHeader("Content-Type", "text/html");
    res.end('<input type="file"><button disabled>Open page 3</button>' +
      '<iframe sandbox="allow-scripts" src="/pdf-local/frame.html" width="950" height="1250"></iframe>');
    return;
  }
  if (req.url === "/favicon.ico") { res.writeHead(204).end(); return; }
  const file = req.url?.startsWith("/pdf-local/") && req.url.slice(11);
  if (req.method !== "GET" || !files.has(file)) { res.writeHead(404).end(); return; }
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.setHeader("Access-Control-Allow-Origin", "*");
  res.setHeader("Content-Type", file === "frame.html" ? "text/html" : "text/javascript");
  if (file === "frame.html") {
    const origin = "http://127.0.0.1:" + server.address().port;
    res.setHeader("Content-Security-Policy",
      `default-src 'none'; script-src ${origin}/pdf-local/ blob:; worker-src blob:; connect-src 'none'`);
  }
  res.end(readFileSync(path.join(assets, file)));
});

async function connect(page, origin) {
  await page.goto(origin, {timeout: 5000});
  return page.evaluate(() => {
    const channel = new MessageChannel();
    window.pdfPort = channel.port1;
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error("frame handshake timed out")), 3000);
      window.pdfPort.onmessage = ({data}) => { clearTimeout(timeout); resolve(data); };
      document.querySelector("iframe").contentWindow.postMessage("asksarn-pdf-connect", "*", [channel.port2]);
    });
  });
}

async function loadFixture(page, fixture) {
  await page.locator('input[type="file"]').setInputFiles(fixture);
  await page.evaluate(async () => {
    window.rpc = message => new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error(message.action + " timed out")), 9000);
      window.pdfPort.onmessage = ({data}) => { clearTimeout(timeout); resolve(data); };
      window.pdfPort.postMessage(message, message.bytes ? [message.bytes] : []);
    });
    window.pdfBytes = await document.querySelector("input").files[0].arrayBuffer();
  });
}

(async () => {
  const fixture = process.argv[2];
  assert(fixture, "Provide the three-page Thai PDF fixture path");
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const origin = "http://127.0.0.1:" + server.address().port;
  const browser = await chromium.launch({executablePath: process.env.ASKSARN_CHROMIUM});
  try {
    const page = await browser.newPage({viewport: {width: 1100, height: 1450}});
    const network = [], logs = [], errors = [], workers = [];
    page.on("request", request => {
      if (/^https?:/.test(request.url())) network.push(request.url());
    });
    page.on("console", message => logs.push(message.text()));
    page.on("pageerror", error => errors.push(error.message));
    page.on("worker", worker => workers.push(worker.url()));
    assert.deepEqual(await connect(page, origin), {ready: true});
    await loadFixture(page, fixture);
    const worker = await page.evaluate(() => fetch("/pdf-local/pdf.worker.classic.js").then(r => r.text()));
    const before = network.length;
    const pages = await page.evaluate(async source => (await window.rpc({
      action: "extract", bytes: window.pdfBytes,
      // Benign CSP negative control in the parser worker itself.
      worker: `fetch(${JSON.stringify(location.origin + "/blocked-probe")})` +
        '.catch(() => console.log("worker fetch blocked"));\n' + source,
    })).pages, worker);
    assert.equal(pages.length, 3);
    assert.match(pages[0], /ครัวญี่ปุ่น/);
    assert.equal(pages[1], "");
    assert.match(pages[2], /ราเม็งโชยุ/);
    const frame = page.frames()[1];
    assert.equal(await frame.evaluate(() => self.origin), "null");
    assert.equal(await frame.evaluate(async url => {
      try { await fetch(url); return false; } catch { return true; }
    }, origin + "/blocked-frame-probe"), true);
    await page.evaluate(() => {
      const button = document.querySelector("button");
      button.disabled = false;
      button.onclick = async () => {
        window.rendered = (await window.rpc({action: "render", page: 3})).page;
      };
    });
    await page.getByRole("button", {name: "Open page 3"}).click();
    await page.waitForFunction(() => window.rendered === 3, null, {timeout: 9000});
    const canvas = frame.locator('canvas[data-page="3"]');
    assert(await canvas.evaluate(c => c.getContext("2d").getImageData(0, 0, c.width, c.height)
      .data.some((value, i) => i % 4 !== 3 && value < 230)));
    if (process.env.ASKSARN_SCREENSHOT_DIR)
      await canvas.screenshot({path: path.join(process.env.ASKSARN_SCREENSHOT_DIR, "browser-page3.png")});
    assert.deepEqual(network.slice(before), []);
    assert(requests.every(([method, url]) => method === "GET" && !url.includes("blocked")));
    assert(workers.some(url => url.startsWith("blob:null/")));
    assert(logs.some(message => message.includes("worker fetch blocked")));
    assert.deepEqual(errors, []);
    console.log("PASS Thai extraction, blank physical page 2, citation opens page 3, opaque worker, CSP blocks fetch, zero upload/network after assets");

    assert.deepEqual(await connect(page, origin), {ready: true});
    await loadFixture(page, fixture);
    const timeout = await page.evaluate(() => window.rpc({action: "extract", bytes: window.pdfBytes,
      worker: "/* Starts but never sends PDF.js ready. */"}));
    assert.deepEqual(timeout, {error: "worker_timeout"});
    console.log("PASS silent worker produces a bounded timeout");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; })
  .finally(() => server.close());
