// Keep read-only inspection out of the save and presentation preview queue.
export async function inspectPhoto(button, read) {
  const dialog = document.getElementById("inspection");
  const status = dialog.querySelector("[role=status]");
  const image = dialog.querySelector("img");
  const exact = button.dataset.inspect;
  const controller = new AbortController();
  dialog.querySelector("h2").textContent = exact;
  status.textContent = "Loading photo…";
  function close() {
    controller.abort();
    image.hidden = true;
    image.removeAttribute("src");
    image.alt = "";
    dialog.close();
  }
  dialog.querySelector("button").onclick = close;
  dialog.oncancel = close;
  window.addEventListener("pagehide", close, {signal: controller.signal});
  button.focus({preventScroll: true});
  dialog.showModal();
  try {
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]);
    const data = await read(exact, signal);
    if (controller.signal.aborted) return;
    if (data.expired) status.textContent = "Sign in and resume this draft.";
    else if (data.conflict) status.textContent = "Draft changed. Check the latest draft and try again.";
    else if (data.error) status.textContent = data.error;
    else {
      image.alt = exact;
      image.src = "data:image/jpeg;base64," + data.photo;
      await image.decode();
      if (controller.signal.aborted) return;
      image.hidden = false;
      status.textContent = "";
    }
  } catch {
    if (!controller.signal.aborted) status.textContent = "Could not load photo. Check the connection and try again.";
  }
}
