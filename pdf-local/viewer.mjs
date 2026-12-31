// Each file owns a fresh opaque frame and a single private message port.
export function createViewer(file, {onTimeout, checkExpiry}) {
  const dialog = document.getElementById("local-pdf-viewer").content.firstElementChild.cloneNode(true);
  const close = dialog.querySelector("[data-close]");
  close.onclick = () => dialog.close();
  const status = dialog.querySelector("[role=status]");
  const frame = dialog.querySelector("iframe");
  const navigation = dialog.querySelector("form");
  const previous = navigation.querySelector("[data-previous]");
  const next = navigation.querySelector("[data-next]");
  const jump = navigation.querySelector("input");
  const go = navigation.querySelector("[type=submit]");
  const {port1: port, port2} = new MessageChannel();
  const controller = new AbortController();
  const {signal} = controller;
  let pending, binding, view;
  function dispose() {
    controller.abort();
    clearTimeout(timer);
    port.close();
    dialog.close();
    dialog.remove();
    file = binding = view = null;
  }
  const timer = setTimeout(dispose, 30000);

  function receive(send) {
    return new Promise((resolve, reject) => {
      signal.throwIfAborted();
      const cancel = () => reject(new Error("หยุดอ่าน PDF แล้ว"));
      signal.addEventListener("abort", cancel, {once: true});
      port.onmessage = ({data}) => {
        signal.removeEventListener("abort", cancel);
        port.onmessage = null;
        if (!data || data.error) reject(new Error("อ่าน PDF ไม่สำเร็จ กรุณาเลือก PDF ที่มีข้อความและไม่มีฟอร์มหรือลิงก์ภายนอก"));
        else resolve(data);
      };
      send();
    });
  }

  async function extract(allowOCR = false) {
    const ready = await receive(() => {
      frame.onload = () => {
        frame.onload = null;
        frame.contentWindow.postMessage("asksarn-pdf-connect", "*", [port2]);
      };
      frame.src = "/upload-beta/pdf-local/frame.html";
      document.body.append(dialog);
    });
    if (ready.ready !== true) throw Error("เริ่มอ่าน PDF ไม่สำเร็จ");
    const response = await fetch("/upload-beta/pdf-local/pdf.worker.classic.js", {signal, redirect:"error"});
    if (!response.ok) throw Error("โหลดตัวอ่าน PDF ไม่สำเร็จ");
    const [worker, bytes] = await Promise.all([response.text(), file.arrayBuffer()]);
    const {pages, candidates} = await receive(() => port.postMessage({action:"extract", bytes, worker, allowOCR}, [bytes]));
    clearTimeout(timer);
    if (!Array.isArray(pages) || !pages.length || pages.length > 50 ||
        pages.some(t => typeof t !== "string") || pages.reduce((n, t) => n + [...t].length, 0) > 500_000)
      throw Error("ข้อมูลหน้า PDF ไม่ถูกต้อง");
    if (!allowOCR || !candidates?.length) return {pages};
    if (!Array.isArray(candidates) || candidates.length > pages.length ||
        new Set(candidates).size !== candidates.length ||
        candidates.some(n => !Number.isInteger(n) || pages[n-1] !== ""))
      throw Error("ข้อมูลหน้า PDF ไม่ถูกต้อง");
    const loadTimer = setTimeout(dispose, 10000);
    let review;
    try {
      ({review} = await Promise.race([
        import("/upload-beta/ocr-local/review.mjs"),
        new Promise((_, reject) => signal.addEventListener("abort",
          () => reject(Error("หยุดอ่าน PDF แล้ว")), {once:true}))
      ]));
    } finally { clearTimeout(loadTimer); }
    signal.throwIfAborted();
    const rpc = (message, ports = []) => receive(() => port.postMessage(message, ports));
    return review({dialog, pages, candidates, rpc, signal, dispose, checkExpiry});
  }

  function matches(doc) {
    return !!file && !!binding && binding.id === doc?.key && binding.revision === doc.revision;
  }

  function updateNavigation() {
    previous.disabled = pending || view.page <= 1;
    next.disabled = pending || view.page >= view.doc.page_count;
    jump.disabled = go.disabled = pending;
  }

  async function showPage(page) {
    checkExpiry();
    if (!view || !dialog.open || pending) return;
    const {doc, browse} = view;
    if (!matches(doc) || !Number.isInteger(page) || page < 1 || page > doc.page_count) return;
    view.page = page;
    jump.value = page;
    pending = true;
    updateNavigation();
    frame.parentElement.removeAttribute("data-rendered");
    status.textContent = "กำลังเปิดหน้า " + page;
    const timeout = setTimeout(() => {
      dispose();
      onTimeout();
    }, 15000);
    try {
      const reply = await receive(() => port.postMessage({action:"render", page}));
      if (reply.page !== page || !matches(doc)) throw Error();
      frame.parentElement.setAttribute("data-rendered", "");
      status.textContent = browse ? `หน้า ${page} / ${doc.page_count}` : "หน้า " + page;
    } catch {
      status.textContent = "เปิดหน้านี้ไม่สำเร็จ";
    } finally {
      clearTimeout(timeout);
      pending = false;
      if (view) updateNavigation();
    }
  }

  function browseTo(page) {
    if (view?.browse) showPage(page);
  }

  previous.onclick = () => browseTo(view?.page - 1);
  next.onclick = () => browseTo(view?.page + 1);
  navigation.onsubmit = event => {
    event.preventDefault();
    browseTo(jump.valueAsNumber);
  };

  function open(doc, page, browse = false) {
    if (pending || !matches(doc) || !Number.isInteger(page) || page < 1 || page > doc.page_count) return;
    view = {doc, page, browse};
    navigation.hidden = !browse;
    jump.max = doc.page_count;
    dialog.showModal();
    dialog.scrollTop = 0;
    showPage(page);
  }
  return {extract, dispose, matches, open, bind(accepted) { binding = accepted; }};
}
