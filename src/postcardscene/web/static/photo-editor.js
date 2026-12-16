import { checks, groupAt, render, reveal } from "./photo-selection.js";

const get = id => document.getElementById(id);
const workspace = get("workspace");
const settings = get("settings");
const history = [];
let folder = {};
let revision = workspace.dataset.revision;
let blocked = Number(workspace.dataset.blocked);
let proof = null;
let dirty = false;
let busy = false;
let stopped = false;
let closing = false;
let failed = null;
let timer;

function invalidate() {
  proof = null;
  get("result").replaceChildren();
  get("save").disabled = true;
}

function validate() {
  const name = get("name").value;
  const seconds = get("seconds").value;
  let hint = "";
  if (!name.trim() || [...name].length > 128) hint = "Enter a name of 1–128 characters.";
  else if (!/^\d+$/.test(seconds) || +seconds < 1 || +seconds > 86400) hint = "Fix seconds to preview.";
  else if (!get("choices").querySelector("article")) hint = "Add a folder or a photo to preview.";
  else if (blocked) hint = "Remove changed locations and reselect to preview.";
  get("hint").textContent = hint;
  const pending = busy || dirty || stopped || Boolean(failed);
  get("preview").disabled = pending || Boolean(hint);
  get("save").disabled = pending || !proof;
  get("check").disabled = pending || !get("choices").querySelector("article");
  workspace.ariaBusy = String(busy);
}

function message(text, target = "selection", retry = null, expired = false) {
  closing = false;
  get("reason").textContent = text;
  get("problem").href = "#" + target;
  get("problem").textContent = "Go to " + (target.startsWith("group-") ? "affected group" : target);
  get("problem").onclick = event => {
    event.preventDefault();
    if (get("selection").contains(get(target))) reveal(get(target));
    else get(target)?.focus();
  };
  get("retry").hidden = !retry;
  get("retry").onclick = retry;
  get("reload").hidden = !stopped || expired;
  get("signin").hidden = !expired;
  get("error").hidden = false;
  get("error").focus();
}

function stop(expired, reason) {
  stopped = true;
  clearTimeout(timer);
  invalidate();
  get("status").textContent = "Saving stopped";
  const recovery = expired
    ? "Sign in and Resume. If a backup was restored, only changes through its capture are available."
    : "Check Drafts and saved presentations. Reload the latest draft if it still exists.";
  message(reason + " " + recovery + " Compare this tab and reapply changes manually.", "selection", null, expired);
}

async function post(action, fields, token = revision) {
  const body = new FormData();
  body.set("csrf_token", workspace.dataset.csrf);
  body.set("revision", token);
  body.set("action", action);
  for (const [key, value] of Object.entries(fields)) body.set(key, value);
  const response = await fetch(location.pathname, {
    method: "POST", body, signal: AbortSignal.timeout(12000),
  });
  if (response.redirected || [400, 401, 403].includes(response.status)) return { expired: true };
  return response.json();
}

async function uncertain() {
  get("status").textContent = "Checking save status…";
  try {
    const state = await post("status", {});
    if (state.revision === revision) return { storage: true, error: "No new revision confirmed." };
    if (state.expired) return state;
  } catch {
    // No reliable acknowledgement. Never replay a possibly committed operation.
  }
  return { conflict: true, error: "Save result unknown." };
}

function problem(action, fields, data, write) {
  if (data.expired || data.conflict) return stop(data.expired, data.error || "Session unavailable.");
  if (write) {
    failed = { action, fields };
    get("status").textContent = "Changes not saved";
  }
  const target = {browse: "path", list_photos: "list", settings: "playback", add: fields.exact ? "exact" : "selection"};
  const link = data.index == null ? target[action] : "group-" + data.index;
  const retry = () => run(action, fields);
  if (action === "save") invalidate();
  const path = data.index == null ? fields.path : get(link)?.dataset.path;
  message((path ? path + " · " : "") + data.error, link, action === "save" ? null : retry);
}

function saved(data, action, fields) {
  revision = data.revision;
  blocked = data.blocked.length;
  render(data, folder);
  if (data.low) get("low").hidden = false;
  if (!dirty) get("status").textContent = "Draft saved · " + new Date(data.modified).toLocaleString();
  const notice = get("notice");
  notice.replaceChildren();
  if (data.duplicate) {
    const group = groupAt(fields, !fields.scope, fields.scope === "recursive");
    const link = document.createElement("a");
    link.href = "#" + group.id;
    link.textContent = "Already selected";
    notice.append(link);
    reveal(notice.firstChild);
  }
  if (data.unresolved) {
    const pair = document.querySelector("[data-unresolved]");
    message(data.unresolved + " overlaps need a choice before saving.", pair.id);
    get("problem").textContent = "Review overlap";
  }
  if (action === "preview" && !dirty) {
    proof = data.proof;
    get("result").innerHTML = data.preview;
    if (proof) get("samples").focus();
  }
}

function listing(data, action, fields) {
  if (action === "browse") {
    if (fields.back) history.pop();
    else if (folder.path) {
      history.push(folder);
      if (history.length > 32) history.shift();
    }
    folder = {kind: data.kind, path: data.path};
    get("path").value = folder.path;
    get("kind").value = folder.kind;
    get("folder").innerHTML = data.html;
    get("location").prepend(folder.kind === "local_directory" ? "Local · " : "Network · ");
    get("back").disabled = !history.length;
    get("location").focus();
  } else {
    get("candidates").innerHTML = data.html;
    get("candidates").hidden = false;
    get("list").setAttribute("aria-expanded", "true");
    checks(folder);
  }
}

async function run(action, fields = {}) {
  if (busy || stopped) return;
  busy = true;
  failed = null;
  get("error").hidden = true;
  const write = ["settings", "add", "remove", "decide"].includes(action);
  if (write) get("status").textContent = "Saving…";
  if (action !== "browse" && action !== "list_photos" && action !== "save") invalidate();
  const labels = {browse: "Opening", list_photos: "Listing photos", preview: "Previewing photos", compare: "Checking overlap", save: "Saving inactive"};
  get("busy").textContent = (labels[action] || "Updating draft") + "… " + (fields.path || "");
  validate();
  let data;
  try {
    data = await post(action, fields);
    if (data.html && !data.error) {
      const current = await post("status", {}, data.revision);
      if (!current.revision) data = current;
    }
  } catch {
    data = await uncertain();
  }
  if (stopped) return;
  busy = false;
  get("busy").textContent = "";
  if (data.error || data.expired) problem(action, fields, data, write);
  else if (data.url) {
    stopped = true;
    location.assign(data.url);
    return;
  } else if (data.revision) saved(data, action, fields);
  else listing(data, action, fields);
  validate();
  if (stopped || failed) return;
  if (dirty) flush();
  else if (closing) location.assign(workspace.dataset.home);
  else if (write && data.groups > 1 && !blocked) run("compare");
}

function flush() {
  if (!dirty || busy || stopped || failed) return;
  clearTimeout(timer);
  dirty = false;
  run("settings", Object.fromEntries(new FormData(settings)));
}

settings.onsubmit = event => event.preventDefault();
settings.oninput = () => {
  if (stopped) return;
  dirty = true;
  if (failed?.action === "settings") failed = null;
  invalidate();
  clearTimeout(timer);
  get("status").textContent = "Saving…";
  validate();
  timer = setTimeout(flush, 400);
};
settings.addEventListener("focusout", flush);
get("close").onclick = () => {
  if (failed || stopped) return get("error").focus();
  closing = true;
  if (dirty) flush();
  else if (!busy) location.assign(workspace.dataset.home);
};
get("leave").onclick = () => { stopped = true; };
window.addEventListener("beforeunload", event => {
  if (!stopped && (busy || dirty || failed)) {
    event.preventDefault();
    event.returnValue = true;
  }
});
window.addEventListener("pagehide", () => {
  stopped = true;
  invalidate();
});
window.addEventListener("pageshow", event => {
  if (event.persisted) stop(false, "This page was closed.");
});

get("open").onsubmit = event => {
  event.preventDefault();
  run("browse", {kind: get("kind").value, path: get("path").value});
};
workspace.addEventListener("submit", event => {
  event.preventDefault();
  if (busy || stopped || failed) return;
  if (event.target.id === "lookup") run("add", {...folder, exact: get("exact").value});
  if (event.target.hasAttribute("data-decision")) {
    run("decide", Object.fromEntries(new FormData(event.target, event.submitter)));
  }
});
workspace.addEventListener("change", event => {
  if (event.target.name !== "pick") return;
  if (busy || stopped || failed) return checks(folder);
  if (event.target.checked) run("add", {...folder, pick: event.target.value});
  else {
    const group = groupAt(folder, true);
    run("remove", {index: group.dataset.index, photo: event.target.value});
  }
});

workspace.addEventListener("click", event => {
  const button = event.target.closest("button");
  if (!button || stopped || busy) return;
  const data = button.dataset;
  const group = button.closest("article")?.dataset;
  if (failed) {
    if (data.remove == null && !data.photo) return;
    checks(folder);
  }
  if (data.root) run("browse", {kind: get("kind").value, path: data.root});
  if (data.browse) run("browse", {...folder, path: data.browse});
  if (data.open != null) run("browse", {kind: group.kind, path: group.path});
  if (data.remove != null) run("remove", {index: group.index});
  if (data.photo) run("remove", {index: group.index, photo: data.photo});
  if (button.id === "back") run("browse", {...history.at(-1), back: true});
  if (button.id === "add-folder") run("add", {...folder, scope: get("scope").value});
  if (button.id === "check") run("compare");
  if (button.id === "preview") run("preview");
  if (button.id === "save") run("save", {proof});
  if (button.id === "list") {
    const panel = get("candidates");
    if (!panel.children.length) run("list_photos", folder);
    else {
      panel.hidden = !panel.hidden;
      button.setAttribute("aria-expanded", String(!panel.hidden));
    }
  }
});
validate();
