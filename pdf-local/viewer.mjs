// Each file owns a fresh opaque frame and a single private message port.
export function createViewer(file, onTimeout) {
  const dialog = document.createElement("dialog");
  const close = document.createElement("button");
  close.textContent = "ปิด";
  close.onclick = () => dialog.close();
  const status = document.createElement("p");
  const frame = document.createElement("iframe");
  frame.title = "ต้นฉบับ PDF ในเครื่อง";
  frame.sandbox = "allow-scripts";
  frame.width = "880";
  frame.height = "1240";
  frame.style.maxWidth = "85vw";
  const {port1: port, port2} = new MessageChannel();
  const controller = new AbortController();
  const {signal} = controller;
  let pending, binding;
  function dispose() {
    controller.abort();
    clearTimeout(timer);
    port.close();
    dialog.close();
    dialog.remove();
    file = binding = null;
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

  async function extract() {
    const ready = await receive(() => {
      frame.onload = () => {
        frame.onload = null;
        frame.contentWindow.postMessage("asksarn-pdf-connect", "*", [port2]);
      };
      frame.src = "/upload-beta/pdf-local/frame.html";
      dialog.append(close, status, frame);
      document.body.append(dialog);
    });
    if (ready.ready !== true) throw Error("เริ่มอ่าน PDF ไม่สำเร็จ");
    const response = await fetch("/upload-beta/pdf-local/pdf.worker.classic.js", {signal, redirect:"error"});
    if (!response.ok) throw Error("โหลดตัวอ่าน PDF ไม่สำเร็จ");
    const [worker, bytes] = await Promise.all([response.text(), file.arrayBuffer()]);
    const {pages} = await receive(() => port.postMessage({action:"extract", bytes, worker}, [bytes]));
    clearTimeout(timer);
    if (!Array.isArray(pages) || !pages.length || pages.length > 50 ||
        pages.some(t => typeof t !== "string") || pages.reduce((n, t) => n + [...t].length, 0) > 500_000)
      throw Error("ข้อมูลหน้า PDF ไม่ถูกต้อง");
    return pages;
  }

  function matches(doc) {
    return !!file && !!binding && binding.id === doc?.key && binding.revision === doc.revision;
  }

  async function open(doc, page) {
    if (pending || !matches(doc) || !Number.isInteger(page) || page < 1 || page > doc.page_count) return;
    pending = true;
    status.textContent = "กำลังเปิดหน้า " + page;
    dialog.showModal();
    dialog.scrollTop = 0;
    const timeout = setTimeout(() => {
      dispose();
      onTimeout();
    }, 15000);
    try {
      const reply = await receive(() => port.postMessage({action:"render", page}));
      if (reply.page !== page || !matches(doc)) throw Error();
      status.textContent = "หน้า " + page;
    } catch {
      status.textContent = "เปิดหน้านี้ไม่สำเร็จ";
    } finally {
      clearTimeout(timeout);
      pending = false;
    }
  }
  return {extract, dispose, matches, open, bind(accepted) { binding = accepted; }};
}
