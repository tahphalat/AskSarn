// Hash-pinned bootstrap inside an opaque, network-denied document.
function start(event) {
  if (parent === self || event.source !== parent || event.ports.length !== 2 ||
      event.data?.type !== "start" || !/^[a-f0-9]{32}$/.test(event.data.job)) return;
  removeEventListener("message", start);
  const [control, pixels] = event.ports;
  const {wasm, model, job} = event.data;
  const url = URL.createObjectURL(new Blob([__WORKER__], {type: "text/javascript"}));
  const worker = new Worker(url);
  function stop() {
    worker.terminate();
    URL.revokeObjectURL(url);
    control.close();
  }
  worker.onerror = () => { control.postMessage({job, error: true}); stop(); };
  control.onmessage = stop;
  worker.postMessage({job, wasm, model, pixels},
    [wasm, model, pixels]);
  worker.onmessage = ({data}) => control.postMessage(data);
  addEventListener("pagehide", stop, {once: true});
}
addEventListener("message", start);
