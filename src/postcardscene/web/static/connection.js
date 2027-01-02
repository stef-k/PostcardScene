import { dataForm } from "./data-form.js";
import { weatherForm } from "./weather-form.js";
const byId = (id) => document.getElementById(id);
const form = byId("connection");
const fields = form.elements;
const feedback = byId("feedback");
const test = byId("test");
const grants = JSON.parse(form.dataset.grants);
const dialog = byId("decision");
const review = byId("review-label");
const required = !review.hidden;
const weather = fields.nonce && weatherForm(form, run);
const wasPrivate = fields.network?.value === "private";
const immich = fields.provider?.value === "immich";
const panel =
  ["feed", "mapped_json"].includes(fields.provider?.value) && dataForm(form);
const targetFields = panel
  ? ["origin", "network", "auth"]
  : immich
    ? ["origin", "network"]
    : ["origin", "project", "network", "auth"];
const target = () => targetFields.map((name) => fields[name].value).join("\n");
const original = weather ? "" : target();
let dirty = false,
  saving = false,
  replacing = false,
  generation = 0,
  handle;
let addresses = "";
function update() {
  const privateMode = fields.network.value === "private";
  byId("private").hidden = !privateMode;
  let origin = fields.origin.value;
  try {
    const url = new URL(origin);
    origin = "https://" + url.hostname + ":" + (url.port || 443);
  } catch {
    /* The server validates enrollment. */
  }
  addresses = privateMode ? (grants[origin] || []).join(" ") : "";
  byId("approved").textContent = addresses
    ? "Approved addresses · " + addresses
    : "No approved addresses";
  review.hidden =
    !required &&
    !(
      (privateMode || wasPrivate) &&
      (!fields.instance.value || target() !== original)
    );
  byId("scope").textContent =
    origin +
    (immich || panel ? "" : " · project " + fields.project.value) +
    " · " +
    (privateMode ? addresses : "Public");
  const anonymous = fields.auth?.value === "anonymous";
  if (byId("clear-access")) byId("clear-access").hidden = !anonymous;
  byId("credential").hidden =
    anonymous ||
    (byId("replace") && !replacing && target() === original && !required);
}
if (!weather) update();
if (!weather)
  byId("replace")?.addEventListener("click", () => {
    replacing = true;
    if (!immich) fields.auth.value = "token";
    (immich ? fields.token : fields.auth).dispatchEvent(
      new Event("input", { bubbles: true }),
    );
    update();
    fields.token.focus();
  });

async function send(op, extra = {}) {
  const data = new URLSearchParams({ op, ...extra });
  for (const name of ["csrf_token", "instance", "revision"])
    data.set(name, fields[name].value);
  if (weather) data.set("nonce", fields.nonce.value);
  if (op === "search") {
    data.set("query", fields.query.value);
    if (fields.permission.checked) data.set("permission", "yes");
  }
  if (op === "test" || op === "save") {
    for (const [name, value] of new FormData(form)) data.set(name, value);
    if (!weather) data.set("addresses", addresses);
    if (weather) data.delete("query");
    if (weather && op === "test" && fields.member.value !== "pirate")
      data.delete("token");
  }
  try {
    const response = await fetch(form.action, {
      method: "POST",
      body: data,
      keepalive: op === "cancel",
      redirect: "error",
      signal: AbortSignal.timeout(6000),
    });
    if (!response.ok && [400, 401, 403].includes(response.status) && panel)
      panel.clear();
    if ([400, 401, 403].includes(response.status)) fields.token.value = "";
    return await response.json();
  } catch {
    if (panel) panel.clear();
    fields.token.value = "";
    return {
      error: "storage",
      message:
        "Could not confirm the response. Reload to check saved settings and sign in again if needed.",
    };
  }
}
function stop() {
  generation++;
  if (handle) send("cancel", { handle });
  handle = null;
  test.textContent = panel?.label || "Test connection";
  if (weather) {
    if (byId("search").textContent === "Cancel search")
      byId("places").replaceChildren();
    byId("search").textContent = "Find places";
  }
}
function report(result, prefix = "") {
  if (panel && result.error === "endpoint") result.error = "origin";
  if (panel && result.error === "rights") result.error = "permission";
  feedback.textContent = prefix + result.message;
  byId("reload").hidden = !["storage", "conflict"].includes(result.error);
  const control =
    [
      "name",
      "credit",
      "origin",
      "project",
      "token",
      "minutes",
      "clear",
      "query",
      "choice",
      "permission",
      "consent0",
      "consent1",
      "review",
    ].includes(result.error) && fields[result.error];
  if (control && byId(result.error + "-error")) {
    if (control === fields.token) {
      byId("credential").hidden = false;
      fields.token.disabled = false;
    }
    control.setAttribute("aria-invalid", "true");
    byId(result.error + "-error").textContent = feedback.textContent;
    if (control === fields.choice) byId("places").focus();
    else control.focus();
    control.scrollIntoView({ block: "center" });
  } else if (result.choices) byId("places").scrollIntoView({ block: "center" });
  else feedback.scrollIntoView({ block: "nearest" });
}
function clearError(control) {
  control.removeAttribute("aria-invalid");
  const error = byId(control.name + "-error");
  if (error) error.textContent = "";
}
form.addEventListener("input", (e) => {
  dirty = true;
  stop();
  feedback.textContent = "";
  clearError(e.target);
  if (panel && [...targetFields, "token"].includes(e.target.name))
    panel.clear();
  if (targetFields.includes(e.target.name)) {
    fields.token.value = "";
    fields.review.checked = false;
    if (fields.clear) {
      fields.clear.checked = false;
      clearError(fields.clear);
    }
    update();
  }
});
test.onclick = () => run("test");
async function run(op) {
  if (
    test.textContent === "Cancel test" ||
    (weather && byId("search").textContent === "Cancel search")
  ) {
    stop();
    feedback.textContent = "Test cancelled.";
    return;
  }
  if (panel && op === "test") panel.clear();
  const id = ++generation;
  if (op === "search") byId("search").textContent = "Cancel search";
  else test.textContent = "Cancel test";
  if (op === "search") {
    byId("places").textContent = "Finding places…";
  } else if (op === "save") report({ message: "Verifying and saving…" });
  else report({ message: "Testing…" }, "Test only · ");
  let result = await send(op);
  if (id !== generation) {
    if (result.handle) send("cancel", { handle: result.handle });
    return;
  }
  handle = result.handle;
  while (handle && id === generation) {
    if (["waiting", "testing"].includes(result.reason)) {
      if (op === "search") {
        const places = byId("places");
        const message = result.reason === "waiting" ? result.message : "Finding places…";
        if (places.textContent !== message) {
          places.textContent = message;
          places.scrollIntoView({ block: "nearest" });
        }
      } else feedback.textContent = result.message;
    }
    await new Promise((resolve) => setTimeout(resolve, 1000));
    if (id !== generation) return;
    result = await send("poll", { handle });
    if (!["waiting", "testing"].includes(result.reason)) break;
  }
  if (id !== generation) return;
  handle = null;
  stop();
  if (op === "save" && result.location) {
    dirty = false;
    fields.token.value = "";
    const target = new URL(
      form.dataset.return || result.location,
      location.origin,
    );
    if (form.dataset.return && result.binding)
      target.searchParams.set("immich", result.binding);
    location.assign(target);
    return;
  }
  if (result.error === "sleep" || result.error === "expired")
    fields.token.value = "";
  if (panel && result.content) panel.show(result);
  if (weather) weather(result);
  report(
    result,
    op === "save" ? "Save · " : op === "search" ? "Search · " : "Test only · ",
  );
}
async function commit(op) {
  if (saving) return;
  saving = true;
  stop();
  byId("save").disabled = true;
  const pending = send(op, { confirm: form.dataset.name });
  form.inert = true;
  const result = await pending;
  form.inert = false;
  if (result.location) {
    dirty = false;
    fields.token.value = "";
    if (form.dataset.return && op === "save") {
      const url = new URL(form.dataset.return, location.origin);
      if (result.binding) url.searchParams.set("weather", result.binding);
      location.assign(url);
    } else location.assign(result.location);
    return;
  }
  saving = false;
  byId("save").disabled = result.error === "storage";
  if (result.error === "storage") {
    if (byId("remove")) byId("remove").disabled = true;
    test.disabled = true;
  }
  report(result);
}
form.onsubmit = (e) => {
  e.preventDefault();
  if (immich) run("save");
  else commit("save");
};
function confirmAction(message, action, accept) {
  dialog.querySelector("p").textContent = message;
  const [cancel, ok] = dialog.querySelectorAll("button");
  cancel.textContent = action === "Remove" ? "Cancel" : "Keep editing";
  cancel.onclick = () => dialog.close();
  ok.textContent = action;
  ok.onclick = () => {
    dialog.close();
    accept();
  };
  dialog.showModal();
}
document.addEventListener("click", (e) => {
  const link = e.target.closest("a");
  if (
    !dirty ||
    !link ||
    link.target === "_blank" ||
    link.getAttribute("href").startsWith("#")
  )
    return;
  e.preventDefault();
  confirmAction("Discard unsaved connection changes?", "Discard", () =>
    location.assign(link.href),
  );
});
window.addEventListener("pagehide", () => {
  if (panel) panel.clear();
  stop();
  fields.token.value = "";
});
if (fields.instance.value) {
  byId("remove").onclick = () =>
    confirmAction(
      "Remove “" +
        form.dataset.name +
        "”? Stored access, cached results and unsaved edits will be lost. Revoke tokens at the provider. Drafts may need repair.",
      "Remove",
      () => commit("remove"),
    );
  if (byId("withdraw"))
    byId("withdraw").onclick = () =>
      confirmAction(
        "Disable this Source and delete its stored key? Saved selections remain. Revoke the key separately in Immich.",
        "Remove key",
        () => commit("withdraw"),
      );
  if (byId("retry"))
    byId("retry").onclick = async () => {
      byId("retry").disabled = true;
      byId("retry-result").textContent = (await send("retry")).message;
      byId("retry").disabled = false;
    };
  async function refresh() {
    if (!document.hidden) {
      const result = await send("status");
      if (
        panel &&
        ["storage", "conflict", "approval", "review", "credential"].includes(
          result.error,
        )
      ) {
        stop();
        panel.clear();
      }
      if (byId("health").textContent !== result.message)
        byId("health").textContent = result.message;
    }
    setTimeout(refresh, 1000);
  }
  if (byId("health")) refresh();
}
