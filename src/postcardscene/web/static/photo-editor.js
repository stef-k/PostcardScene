import { videoPreview } from "./video-preview.js";
import { checks, groupAt, render, reveal } from "./photo-selection.js";

const get = id => document.getElementById(id);
const workspace = get("workspace");
const settings = get("settings");
const history = [];
let folder = {};
let retireVideo;
let revision = workspace.dataset.revision;
let acknowledgement = get("status").textContent;
let blocked = Number(workspace.dataset.blocked);
let proof = null;
let dirty = false;
let busy = false;
let stopped = false;
let closing = false;
let failed = null;
let timer;
let nextAction;
let comparisonDue = false;
const pendingPicks = new Map();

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
  get("seconds").setAttribute("aria-invalid", String(hint.startsWith("Fix seconds")));
  get("name").setAttribute("aria-invalid", String(hint.startsWith("Enter a name")));
  const pending = busy || dirty || pendingPicks.size > 0 || stopped || Boolean(failed);
  get("preview").disabled = pending || Boolean(hint);
  get("save").disabled = pending || !proof;
  get("check").disabled = pending || !get("choices").querySelector("article");
  get("choices").ariaBusy = String(Boolean(busy));
  workspace.ariaBusy = String(Boolean(busy));
  for (const field of settings.elements) field.disabled = busy === "save";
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
  get("folder").inert = true;
  stopped = true;
  retireVideo?.();
  clearTimeout(timer);
  invalidate();
  get("status").textContent = "Saving stopped";
  const recovery = expired
    ? "Sign in and Resume. If a backup was restored, only changes through its capture are available."
    : "Check Drafts and saved presentations. Reload the latest draft if it still exists.";
  message(reason + " " + recovery + " Compare this tab and reapply changes manually.", "selection", null, expired);
}

async function post(action, fields, token = revision, signal = AbortSignal.timeout(12000)) {
  const body = new FormData();
  body.set("csrf_token", workspace.dataset.csrf);
  body.set("revision", token);
  body.set("action", action);
  for (const [key, value] of Object.entries(fields)) body.set(key, value);
  const response = await fetch(location.pathname, {
    method: "POST", body, signal,
  });
  if (response.redirected || [400, 401, 403].includes(response.status)) return { expired: true };
  return response.json();
}

async function uncertain() {
  get("status").textContent = "Checking save status…";
  try {
    const state = await post("status", {});
    if (state.revision === revision) {
      get("status").textContent = acknowledgement;
      return {error: "No new revision confirmed."};
    }
    if (state.expired) return state;
  } catch {
    // No reliable acknowledgement. Never replay a possibly committed operation.
  }
  return { conflict: true, error: "Save result unknown." };
}

function problem(action, fields, data, write, fromListing) {
  if (data.expired || data.conflict) return stop(data.expired, data.error || "Session unavailable.");
  comparisonDue = false;
  nextAction = null;
  if (write) {
    failed = { action, fields };
    get("status").textContent = "Changes not saved";
  }
  const target = {
    browse: "path", list_photos: "list", settings: "playback",
    add: fields.exact ? "exact" : "selection",
  };
  const link = data.index == null ? target[action] : "group-" + data.index;
  const retry = () => {
    if (fromListing) {
      failed = null;
      get("error").hidden = true;
      return flushPick();
    }
    if (action === "settings") fields = Object.fromEntries(new FormData(settings));
    if (fields.exact) fields.exact = get("exact").value;
    run(action, fields);
  };
  if (action === "save") {
    invalidate();
    data.error += " Check the draft and preview again before saving.";
  }
  get("discard").hidden = !write || action === "settings";
  const path = data.index == null ? fields.path : get(link)?.dataset.path;
  message((path ? path + " · " : "") + data.error, link, action === "save" ? null : retry);
}

function saved(data, action, fields) {
  revision = data.revision;
  blocked = data.blocked.length;
  render(data, folder);
  reconcilePicks();
  if (data.low) get("low").hidden = false;
  acknowledgement = "Draft saved · " + new Date(data.modified).toLocaleString();
  if (!dirty && !pendingPicks.size) get("status").textContent = acknowledgement;
  const notice = get("notice");
  if (action !== "compare") notice.replaceChildren();
  if (data.duplicate) {
    const group = groupAt(fields, !fields.scope, fields.scope === "recursive");
    const link = document.createElement("a");
    link.href = "#" + group.id;
    link.textContent = "Already selected";
    notice.append(link);
    reveal(notice.firstChild);
  }
  if (data.repeat) {
    get("repeat").hidden = false;
  }
  if (data.unresolved && !dirty && !pendingPicks.size && !closing) {
    const pair = document.querySelector("[data-unresolved]");
    message(data.unresolved === 1 ? "One overlap needs a choice before saving." :
      data.unresolved + " overlaps need a choice before saving.", pair.id);
    get("problem").textContent = "Review overlap";
  }
  if (action === "preview" && !dirty && !pendingPicks.size) {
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
    retireVideo = videoPreview(get("folder").querySelector("[data-video-preview]"), {...folder, draft: workspace.dataset.draft}, workspace.dataset.csrf);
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

async function run(action, fields = {}, fromListing = false) {
  if (stopped) return;
  if (busy) {
    // A blur may have started a write immediately before the user's click.
    if (busy === "settings" && !nextAction && !pendingPicks.size && action !== "decide") {
      nextAction = {action, fields};
    }
    return;
  }
  busy = action;
  if (action === "browse" || action === "save") {
    retireVideo?.();
    get("folder").inert = true;
  }
  failed = null;
  get("error").hidden = true;
  get("discard").hidden = true;
  const write = ["settings", "add", "remove", "decide"].includes(action);
  if (write) get("status").textContent = "Saving…";
  if (action !== "browse" && action !== "list_photos" && action !== "save") invalidate();
  const labels = {
    browse: "Opening", list_photos: "Listing photos", preview: "Previewing photos",
    compare: "Checking overlap", save: "Saving inactive",
  };
  get("busy").textContent = (labels[action] || "Updating draft") + "… " + (fields.path || "");
  validate();
  const data = await submit(action, fields);
  if (stopped) return;
  busy = false;
  get("folder").inert = false;
  get("busy").textContent = "";
  if (data.error || data.expired) problem(action, fields, data, write, fromListing);
  else if (data.url) {
    stopped = true;
    location.assign(data.url);
    return;
  } else if (data.revision) {
    get("repeat").hidden = true;
    saved(data, action, fields);
    comparisonDue = write && data.groups > 1 && !blocked;
  } else listing(data, action, fields);
  validate();
  drain();
}

// A response can sit in transit while another tab edits or signs out.
async function submit(action, fields) {
  try {
    const data = await post(action, fields);
    if (data.html && !data.error) {
      const current = await post("status", {}, data.revision);
      if (!current.revision) return current;
    }
    return data;
  } catch {
    return uncertain();
  }
}

function drain() {
  if (stopped || failed) return;
  if (dirty) flush();
  else if (pendingPicks.size) flushPick();
  else if (nextAction) {
    const next = nextAction;
    nextAction = null;
    run(next.action, next.fields);
  } else if (closing) location.assign(workspace.dataset.home);
  else if (comparisonDue) {
    comparisonDue = false;
    run("compare");
  }
}

function flush() {
  if (!dirty || busy || stopped || failed) return;
  clearTimeout(timer);
  dirty = false;
  run("settings", Object.fromEntries(new FormData(settings)));
}

settings.onsubmit = event => event.preventDefault();
settings.oninput = event => {
  if (stopped) return;
  dirty = true;
  if (failed?.action === "settings" && !pendingPicks.size) failed = null;
  if (failed) return;
  invalidate();
  clearTimeout(timer);
  get("status").textContent = "Saving…";
  validate();
  if (event.target.type === "text") timer = setTimeout(flush, 400);
  else flush();
};
settings.addEventListener("focusout", flush);
get("close").onclick = () => {
  if (failed || stopped) return get("error").focus();
  closing = true;
  if (dirty) flush();
  else if (!busy) location.assign(workspace.dataset.home);
};
get("discard").onclick = () => {
  pendingPicks.clear();
  failed = null;
  checks(folder);
  get("error").hidden = true;
  get("status").textContent = acknowledgement;
  validate();
  if (dirty) flush();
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
  retireVideo?.();
  invalidate();
});
window.addEventListener("pageshow", event => {
  if (event.persisted) stop(false, "This page was closed.");
});

get("open").onsubmit = event => {
  event.preventDefault();
  if (!failed) run("browse", {kind: get("kind").value, path: get("path").value});
  else get("error").focus();
};
workspace.addEventListener("submit", event => {
  event.preventDefault();
  if (stopped) return;
  if (failed && !failed.fields.exact) return get("error").focus();
  if (event.target.id === "lookup") run("add", {...folder, exact: get("exact").value});
  if (event.target.hasAttribute("data-decision")) {
    run("decide", Object.fromEntries(new FormData(event.target, event.submitter)));
  }
});
// Keep rapid checks in this listing only. Resolve removal positions against
// the acknowledged summary, since unchecking the last pick removes a group.
function reconcilePicks() {
  // Keep the latest intent, including the in-flight pick, until acknowledged.
  for (const row of document.querySelectorAll("[name=pick]")) {
    if (!pendingPicks.has(row.value)) continue;
    const wanted = pendingPicks.get(row.value);
    if (row.checked === wanted) pendingPicks.delete(row.value);
    else row.checked = wanted;
  }
}

function flushPick() {
  const group = checks(folder);
  reconcilePicks();
  if (!pendingPicks.size) {
    if (!dirty) get("status").textContent = acknowledgement;
    validate();
    drain();
    return;
  }
  const [photo, wanted] = pendingPicks.entries().next().value;
  if (wanted) run("add", {...folder, pick: photo}, true);
  else run("remove", {index: group.dataset.index, photo}, true);
}

workspace.addEventListener("change", event => {
  if (event.target.name !== "pick") return;
  if (stopped || failed) {
    event.target.checked = !event.target.checked;
    return get("error").focus();
  }
  if (nextAction || busy === "browse" || busy === "save") return checks(folder);
  if (event.target.dataset.included) {
    event.target.checked = true;
    reveal(get(event.target.dataset.included));
    return;
  }
  pendingPicks.set(event.target.value, event.target.checked);
  get("status").textContent = "Saving…";
  invalidate();
  if (!busy) flushPick();
});

// Keep read-only inspection out of the save and presentation preview queue.
async function inspectPhoto(button) {
  const dialog = get("inspection");
  const status = get("photo-status");
  const image = dialog.querySelector("img");
  const exact = button.dataset.inspect;
  const controller = new AbortController();
  get("photo-name").textContent = exact;
  status.textContent = "Loading photo…";
  dialog.querySelector("button").onclick = () => dialog.close();
  dialog.onclose = () => {
    controller.abort();
    image.hidden = true;
    image.removeAttribute("src");
    button.focus({preventScroll: true});
  };
  dialog.showModal();
  try {
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]);
    const data = await post("inspect", {...folder, exact}, revision, signal);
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

function togglePhotos() {
  const panel = get("candidates");
  if (!panel.children.length) run("list_photos", folder);
  else {
    panel.hidden = !panel.hidden;
    get("list").setAttribute("aria-expanded", String(!panel.hidden));
  }
}

workspace.addEventListener("click", event => {
  const button = event.target.closest("button");
  if (button?.hasAttribute("data-inspect") && !stopped) return inspectPhoto(button);
  if (!button || stopped || (busy && busy !== "settings")) return;
  const data = button.dataset;
  const group = button.closest("article")?.dataset;
  if (failed) {
    if (pendingPicks.size || failed.action === "settings" || (data.remove == null && !data.photo)) return;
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
  if (button.id === "list") togglePhotos();
});
validate();
