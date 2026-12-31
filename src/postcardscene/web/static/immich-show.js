import { selectionSummary, availability } from "./immich-selection.js";
const layers = document.querySelectorAll("[data-immich]");
for (const layer of layers)
  layer.textContent =
    " · " + selectionSummary(JSON.parse(layer.dataset.immich));
const check = document.getElementById("checkShow");
const confirm = document.getElementById("confirmShow");
const cancel = document.getElementById("cancelShow");
const status = document.getElementById("showStatus");
let handle = "",
  generation = 0;
async function send(action) {
  const body = new URLSearchParams(new FormData(check.form));
  body.set("action", action);
  body.set("handle", handle);
  const reply = await fetch(location.pathname, {
    method: "POST",
    body,
    redirect: "error",
    keepalive: action === "cancel",
    signal: AbortSignal.timeout(action === "confirm" ? 90000 : 3000),
  });
  const result = await reply.json();
  if (result.error) throw new Error(result.error);
  return result;
}
function reset(message) {
  generation++;
  handle = "";
  status.textContent = message;
  check.hidden = false;
  confirm.hidden = cancel.hidden = true;
}
async function poll(id) {
  if (id !== generation) return;
  try {
    const reply = await send(handle ? "poll" : "start");
    if (id !== generation) return;
    if (reply.handle) handle = reply.handle;
    if (reply.state === "failed") {
      const position = reply.position.join("/");
      const layer = document.querySelector(
        '[data-position="' + position + '"]',
      );
      const detail =
        layer && availability(JSON.parse(layer.dataset.immich), reply);
      reset(
        (detail
          ? "Scene " +
            reply.position[0] +
            " · Layer " +
            reply.position[1] +
            " · " +
            detail
          : reply.message) + " Playback unchanged.",
      );
      return;
    }
    if (reply.state === "ready") {
      const warnings = [];
      for (const layer of layers) {
        const position = layer.dataset.position;
        const missing = reply.missing[position];
        if (missing) {
          const [scene, number] = position.split("/");
          warnings.push(
            "Scene " +
              scene +
              " · Layer " +
              number +
              " · " +
              availability(JSON.parse(layer.dataset.immich), { missing }),
          );
        }
      }
      status.textContent =
        (warnings.length
          ? warnings.join(" ") + " Show will use the available items."
          : "All selections available. Representative media verified.") +
        " Confirm within " +
        reply.remaining +
        " seconds.";
      confirm.hidden = false;
    }
    setTimeout(() => poll(id), 700);
  } catch (e) {
    if (id === generation) reset(e.message + " Retry checks.");
  }
}
check.onclick = () => {
  check.hidden = true;
  cancel.hidden = false;
  status.textContent = "Checking membership and representative media…";
  poll(++generation);
};
cancel.onclick = () => {
  if (handle) send("cancel").catch(() => {});
  reset("Checks cancelled.");
};
confirm.onclick = async () => {
  generation++;
  cancel.hidden = confirm.hidden = true;
  status.textContent = "Confirming show…";
  try {
    const result = await send("confirm");
    location.assign(result.location);
  } catch (error) {
    reset(error.message + " Check the selected show before retrying.");
  }
};

window.addEventListener("pagehide", () => {
  generation++;
  if (handle && !cancel.hidden) send("cancel").catch(() => {});
});
