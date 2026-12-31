import {getDocument, PDFWorker} from "./pdf.min.mjs";

const PAGE_LIMIT = 50;
const TEXT_LIMIT = 500_000;
const FILE_LIMIT = 5 * 1024 * 1024;
let task, doc, worker, workerURL;

function dispose() {
  if (task) task.destroy().catch(() => {});
  worker?.terminate();
  if (workerURL) URL.revokeObjectURL(workerURL);
  const canvas = document.querySelector("canvas");
  canvas.width = canvas.height = 0;
}

function waitForWorker(worker) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => finish("worker_timeout"), 5000);
    function finish(error) {
      clearTimeout(timer);
      worker.removeEventListener("message", ready);
      worker.removeEventListener("error", failed);
      if (error) reject(new Error(error));
      else resolve();
    }
    function ready({data}) {
      if (data?.action === "ready") finish();
    }
    function failed() { finish("worker_unavailable"); }
    worker.addEventListener("message", ready);
    worker.addEventListener("error", failed);
  });
}

async function extract(bytes, workerSource) {
  if (!(bytes instanceof ArrayBuffer) || bytes.byteLength > FILE_LIMIT || doc)
    throw new Error("invalid_pdf");
  workerURL = URL.createObjectURL(new Blob([workerSource], {type: "text/javascript"}));
  // In Chrome an opaque-origin frame can start classic Blob workers, but
  // module Blob workers fail to load. The supplied source is the pinned IIFE.
  worker = new Worker(workerURL);
  await waitForWorker(worker);
  task = getDocument({
    data: new Uint8Array(bytes), worker: new PDFWorker({port: worker}),
    isEvalSupported: false, useWasm: false, useWorkerFetch: false,
    disableFontFace: true, useSystemFonts: false, enableXfa: false, stopAtErrors: true,
  });
  doc = await task.promise;
  if (doc.numPages < 1 || doc.numPages > PAGE_LIMIT) throw new Error("page_limit");
  const {info} = await doc.getMetadata();
  if (info.IsAcroFormPresent || info.IsXFAPresent || await doc.hasJSActions() || await doc.getJSActions())
    throw new Error("active_pdf");
  const pages = [];
  let chars = 0;
  for (let page = 1; page <= doc.numPages; page++) {
    const source = await doc.getPage(page);
    const annotations = await source.getAnnotations();
    if (await source.getJSActions() || annotations.some(a =>
        a.subtype === "Widget" || a.actions || a.url || a.unsafeUrl || a.file ||
        (a.subtype === "Link" && !a.dest)))
      throw new Error("active_pdf");
    const content = await source.getTextContent();
    // Some embedded fonts map decorative glyphs to C0 controls (e.g. U+0018).
    const text = content.items.map(item => item.str === undefined ? "" :
      item.str.replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]/g, " ") + (item.hasEOL ? "\n" : " ")).join("").trim();
    chars += [...text].length;
    if (chars > TEXT_LIMIT) throw new Error("text_limit");
    pages.push(text);
    source.cleanup();
  }
  if (!pages.some(Boolean)) throw new Error("empty_pdf");
  return pages;
}

async function render(page) {
  if (!doc || !Number.isInteger(page) || page < 1 || page > doc.numPages)
    throw new Error("invalid_page");
  const canvas = document.querySelector("canvas");
  canvas.width = canvas.height = 0;
  delete canvas.dataset.page;
  const source = await doc.getPage(page);
  const natural = source.getViewport({scale: 1});
  const width = Math.min(850, Math.max(1, innerWidth - 32));
  const viewport = source.getViewport({scale: Math.min(1.5, width / natural.width, 1200 / natural.height)});
  canvas.width = Math.ceil(viewport.width);
  canvas.height = Math.ceil(viewport.height);
  await source.render({canvas, viewport}).promise;
  canvas.dataset.page = String(page);
  source.cleanup();
}

function connect(event) {
  if (parent === self || event.source !== parent || event.data !== "asksarn-pdf-connect" || event.ports.length !== 1) return;
  removeEventListener("message", connect);
  const [port] = event.ports;
  let busy = false;
  port.onmessage = async ({data}) => {
    if (busy) return;
    busy = true;
    try {
      if (data.action === "extract") port.postMessage({pages: await extract(data.bytes, data.worker)});
      else if (data.action === "render") {
        await render(data.page);
        port.postMessage({page: data.page});
      } else if (data.action === "close") { dispose(); port.close(); }
    } catch (error) {
      const expected = ["page_limit", "text_limit", "empty_pdf", "invalid_page",
                        "worker_timeout", "worker_unavailable"];
      if (data.action === "extract") dispose();
      port.postMessage({error: expected.includes(error.message) ? error.message : "invalid_pdf"});
    } finally { busy = false; }
  };
  port.postMessage({ready: true});
}

addEventListener("message", connect);
addEventListener("pagehide", dispose);
