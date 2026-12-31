// The host fetches only these fixed, digest-checked assets, never URLs from a PDF.
const root = "/upload-beta/ocr-local/";
const error = () => Error("OCR ไม่สำเร็จหรือเกินเวลา ไม่มีการส่งข้อความ กรุณาลองใหม่");
const hex = bytes => Array.from(bytes, x => x.toString(16).padStart(2, "0")).join("");

async function asset(name, size, hash, signal) {
  const response = await fetch(root + name, {credentials:"omit", redirect:"error", signal});
  if (!response.ok) throw error();
  const bytes = await response.arrayBuffer();
  if (bytes.byteLength !== size ||
      hex(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))) !== hash) throw error();
  return bytes;
}

function wait(signal, start) {
  return new Promise((resolve, reject) => {
    signal.throwIfAborted();
    const stop = () => reject(error());
    signal.addEventListener("abort", stop, {once:true});
    start(value => {
      signal.removeEventListener("abort", stop);
      resolve(value);
    });
  });
}

async function recognize(selected, rpc, status, signal, dispose) {
  const job = hex(crypto.getRandomValues(new Uint8Array(16)));
  const frame = document.createElement("iframe");
  frame.hidden = true;
  frame.sandbox = "allow-scripts";
  frame.title = "ตัวอ่านข้อความในเครื่อง";
  const control = new MessageChannel(), pixels = new MessageChannel();
  const port = control.port1;
  const expires = Date.now() + 60000;
  const total = setTimeout(dispose, 60000);
  let deadline = setTimeout(dispose, 10000);
  const cleanup = () => {
    clearTimeout(total);
    clearTimeout(deadline);
    port.postMessage("stop");
    port.close();
    pixels.port1.close();
    frame.remove();
  };
  signal.addEventListener("abort", cleanup, {once:true});
  const reply = () => wait(signal, done => { port.onmessage = event => done(event.data); });
  try {
    status.textContent = "กำลังโหลด OCR ภาษาไทยในเครื่อง…";
    const [wasm, model] = await Promise.all([
      asset("tesseract-core-lstm.wasm", 2855361, "66b17df6e20c5329a17ffa9c202a47eaa3e32500b253d4c7f38e7f2bc01457c3", signal),
      asset("tha.traineddata", 1072600, "294227cc2d1292b0acb28d61d4115c88252b96d466ca90b417cf4cf0c67bf07c", signal),
      wait(signal, done => {
        frame.onload = () => done();
        frame.src = root + "frame.html";
        document.body.append(frame);
      })
    ]);
    signal.throwIfAborted();
    frame.contentWindow.postMessage({type:"start", job, wasm, model}, "*",
      [control.port2, pixels.port2, wasm, model]);
    const ready = await reply();
    if (ready?.job !== job || ready.ready !== true) throw error();
    const results = [];
    for (const [i, page] of selected.entries()) {
      clearTimeout(deadline);
      deadline = setTimeout(dispose, 12000);
      const seq = i + 1;
      status.textContent = "กำลังอ่านหน้า " + page + " (" + seq + "/" + selected.length + ")…";
      const [ack, result] = await Promise.all([
        rpc({action:"ocr", job, seq, page}, i ? [] : [pixels.port1]), reply()
      ]);
      if (Date.now() >= expires || ![ack, result].every(x => x?.job === job && x.seq === seq && x.page === page) ||
          (!result.blank && (typeof result.text !== "string" || result.text.length > 100000 ||
            !Number.isInteger(result.confidence) || result.confidence < 0 || result.confidence > 100)))
        throw error();
      results.push(result);
    }
    return results;
  } finally {
    signal.removeEventListener("abort", cleanup);
    if (!signal.aborted) cleanup();
  }
}

export async function review({dialog, pages, candidates, rpc, signal, dispose, checkExpiry}) {
  const sources = pages.map(text => text ? "N" : "B");
  const panel = document.getElementById("ocr-review").content.firstElementChild.cloneNode(true);
  const el = name => panel.querySelector("[data-" + name + "]");
  const status = dialog.querySelector("[role=status]");
  const title = dialog.querySelector("h2");
  const close = dialog.querySelector("[data-close]");
  const sheet = dialog.querySelector(".pdf-page");
  const summary = () => {
    const labels = {N:"ข้อความเดิม", B:"หน้าว่าง", S:"ข้าม", F:"อ่านไม่ได้", O:"ตรวจ OCR แล้ว"};
    el("summary").textContent = Object.keys(labels).map(key => {
      const nums = sources.flatMap((s,i) => s === key ? [i+1] : []);
      return nums.length ? labels[key] + " หน้า " + nums.join(", ") : "";
    }).filter(Boolean).join(" · ");
  };
  const choose = (...buttons) => wait(signal, done => {
    for (const button of buttons) el(button).onclick = () => done(button);
  });
  const closeReview = event => { event.preventDefault(); dispose(); };
  dialog.addEventListener("cancel", closeReview);
  close.onclick = closeReview;
  close.textContent = "ยกเลิก";
  title.textContent = "ตรวจหน้าที่ไม่มีข้อความ";
  sheet.before(panel);
  sheet.hidden = true;
  dialog.classList.add("reviewing");
  dialog.showModal();
  try {
    // Restrict this trial to desktop layouts until mobile pressure tests pass.
    const desktop = matchMedia("(min-width: 850px) and (pointer: fine)").matches &&
      !navigator.userAgentData?.mobile && navigator.maxTouchPoints < 2;
    status.textContent = desktop ? "0 / 5 หน้า" :
      "OCR รุ่นทดลองใช้ได้บนคอมพิวเตอร์จอกว้างเท่านั้น กรุณาใช้ PDF ที่มีข้อความ";
    for (const n of candidates) {
      sources[n-1] = "S";
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.disabled = !desktop;
      input.value = n;
      label.append(input, " หน้า " + n);
      el("pages").append(label);
    }
    const checked = () => [...el("pages").querySelectorAll(":checked")].map(x => Number(x.value));
    el("pages").onchange = () => {
      const count = checked().length;
      el("start").disabled = !count || count > 5;
      status.textContent = count + " / 5 หน้า";
      for (const input of el("pages").querySelectorAll("input"))
        input.disabled = count >= 5 && !input.checked;
    };
    el("skip-all").hidden = !pages.some(Boolean);
    summary();
    const action = await choose("start", "skip-all");
    checkExpiry();
    signal.throwIfAborted();
    el("select").hidden = true;
    if (action === "start") {
      const selected = checked();
      if (!desktop || !selected.length || selected.length > 5) throw error();
      sheet.hidden = false;
      const results = await recognize(selected, rpc, status, signal, dispose);
      for (const result of results) {
        const {page, text, confidence} = result;
        const i = page-1;
        if (result.blank) { sources[i] = "B"; continue; }
        if (!/[\p{L}\p{N}]/u.test(text)) { sources[i] = "F"; continue; }
        checkExpiry();
        signal.throwIfAborted();
        sheet.removeAttribute("data-rendered");
        const timeout = setTimeout(dispose, 15000);
        try {
          if ((await rpc({action:"render", page})).page !== page) throw error();
        } finally { clearTimeout(timeout); }
        sheet.setAttribute("data-rendered", "");
        title.textContent = "ตรวจ OCR หน้า " + page;
        const low = confidence < 80;
        if (low) sources[i] = "F";
        status.textContent = "คะแนน " + confidence + "/100 · " +
          (low ? "ความมั่นใจต่ำ หน้านี้จะไม่ถูกส่ง กรุณากดข้าม" : "คะแนนสูงก็อ่านตัวเลขผิดได้");
        summary();
        el("edit").hidden = false;
        const field = el("text"), confirm = el("confirm");
        field.dataset.page = page;
        field.dataset.confidence = confidence;
        field.value = text;
        confirm.checked = false;
        field.readOnly = confirm.disabled = low;
        el("accept").disabled = true;
        field.oninput = () => { confirm.checked = false; el("accept").disabled = true; };
        confirm.onchange = () => {
          el("accept").disabled = low || !confirm.checked || !/[\p{L}\p{N}]/u.test(field.value);
        };
        dialog.scrollTop = 0;
        if (await choose("accept", "skip") === "accept" && !low && confirm.checked) {
          pages[i] = field.value.trim();
          sources[i] = "O";
        }
        field.value = "";
        el("edit").hidden = true;
      }
    }
    checkExpiry();
    signal.throwIfAborted();
    sheet.hidden = true;
    sheet.removeAttribute("data-rendered");
    title.textContent = "ตรวจสอบก่อนส่งข้อความ";
    summary();
    el("finish").hidden = false;
    const count = pages.reduce((n,t) => n + [...t].length, 0);
    const valid = count > 0 && count <= 500000;
    status.textContent = valid ? "ส่งเฉพาะข้อความเดิมและหน้าที่ตรวจแล้ว" :
      "ไม่มีข้อความที่ใช้ได้ หรือเกิน 500,000 ตัวอักษร กรุณายกเลิก";
    el("submit").disabled = !valid;
    await choose("submit");
    checkExpiry();
    signal.throwIfAborted();
    return {pages, sources:sources.join("")};
  } finally {
    dialog.removeEventListener("cancel", closeReview);
    dialog.close();
    dialog.classList.remove("reviewing");
    sheet.hidden = false;
    panel.remove();
    title.textContent = "PDF ต้นฉบับ";
    close.textContent = "ปิด";
    close.onclick = () => dialog.close();
  }
}
