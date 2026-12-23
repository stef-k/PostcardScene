// Keep read-only inspection out of the save and presentation preview queue.
export async function inspectPhoto(button, folder, revision, post, stop) {
  const dialog = document.getElementById("inspection");
  const status = dialog.querySelector("[role=status]");
  const image = dialog.querySelector("img");
  const exact = button.dataset.inspect;
  const controller = new AbortController();
  dialog.querySelector("h2").textContent = exact;
  status.textContent = "Loading photo…";
  function clearImage() {
    image.hidden = true;
    image.removeAttribute("src");
    image.alt = "";
  }
  function close() {
    controller.abort();
    clearImage();
    dialog.close();
  }
  dialog.querySelector("button").onclick = close;
  dialog.oncancel = close;
  window.addEventListener("pagehide", close, {signal: controller.signal});
  button.focus({preventScroll: true});
  dialog.showModal();
  const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]);
  let checking = false;
  function refuse(data = {}) {
    if (controller.signal.aborted) return;
    clearImage();
    if (data.expired || data.conflict) stop(data);
    else if (checking) stop({error: "Couldn’t check the draft. Check your connection."});
    if (data.expired) status.textContent = "Sign in and resume this draft.";
    else if (data.conflict) status.textContent = "Draft changed. Check the latest draft and try again.";
    else if (checking) status.textContent = "Couldn’t check the draft. Close to review recovery options.";
    else status.textContent = data.error || "Could not load photo. Check the connection and try again.";
  }
  const timeout = () => refuse();
  signal.addEventListener("abort", timeout);
  try {
    const data = await post("inspect", {...folder, exact}, revision, signal);
    signal.throwIfAborted();
    if (!data.photo || data.error || data.expired || data.conflict) return refuse(data);
    image.alt = exact;
    image.src = "data:image/jpeg;base64," + data.photo;
    await image.decode();
    signal.throwIfAborted();
    // The authorized response may have waited in transit or in the decoder.
    checking = true;
    const current = await post("status", {}, revision, signal);
    signal.throwIfAborted();
    if (!revision || current.revision !== revision || current.error || current.expired || current.conflict) {
      return refuse(current);
    }
    image.hidden = false;
    status.textContent = "";
  } catch {
    if (!signal.aborted) refuse();
  } finally {
    signal.removeEventListener("abort", timeout);
  }
}
