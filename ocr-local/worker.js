// Appended to the pinned core by ocr_assets.py. Only grayscale data arrives
// from PDF.js, never file bytes, paths, encoded images or executable inputs.
self.onmessage = async ({data: {job, wasm, model, pixels}}) => {
  self.onmessage = null;
  let memory;
  const fail = () => { pixels.close(); self.postMessage({job, error:true}); };
  try {
    if (wasm.byteLength !== 2855361 || model.byteLength !== 1072600) return fail();
    const core = await TesseractCore({
      instantiateWasm(imports, done) {
        const module = new WebAssembly.Module(wasm);
        const instance = new WebAssembly.Instance(module, imports);
        memory = Object.values(instance.exports).find(x => x instanceof WebAssembly.Memory);
        done(instance, module);
        return instance.exports;
      }
    });
    core.FS.writeFile("/tha.traineddata", new Uint8Array(model));
    const api = new core.TessBaseAPI();
    if (api.Init(null, "tha", 1) !== 0) return fail();
    api.SetPageSegMode(6);
    let sequence = 0;
    const seen = new Set();
    pixels.onmessage = ({data}) => {
      try {
        const {page, width, height, buffer} = data;
        const size = width * height;
        if (data.job !== job || data.seq !== ++sequence || sequence > 5 ||
            !Number.isInteger(page) || page < 1 || page > 50 || seen.has(page) ||
            ![width,height].every(x => Number.isInteger(x) && x >= 1 && x <= 2400) ||
            size > 2400000 || !(buffer instanceof ArrayBuffer) || buffer.byteLength !== size) return fail();
        seen.add(page);
        if (new Uint8Array(buffer).every(value => value === 255)) {
          self.postMessage({job, seq:sequence, page, blank:true});
          return;
        }
        const ptr = core._malloc(size);
        if (!ptr) return fail();
        try {
          new Uint8Array(memory.buffer, ptr, size).set(new Uint8Array(buffer));
          api.SetImage(ptr, width, height, 1, width);
          api.SetSourceResolution(180);
          if (api.Recognize(null) !== 0) return fail();
          const text = api.GetUTF8Text().trim(), confidence = api.MeanTextConf();
          if (memory.buffer.byteLength > 64 * 1024 * 1024 || text.length > 100000) return fail();
          self.postMessage({job, seq: sequence, page, text, confidence});
        } finally {
          api.Clear();
          core._free(ptr);
        }
      } catch { fail(); }
    };
    self.postMessage({job, ready:true});
  } catch { fail(); }
};
