import { selectionSummary } from "./immich-selection.js";
const layers = document.querySelectorAll("[data-immich]");
for (const layer of layers)
  layer.textContent = " · " + selectionSummary(JSON.parse(layer.dataset.immich));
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
    if (reply.state === "ready") {
      status.textContent =
        "Media verified. Confirm within " + reply.remaining + " seconds.";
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
