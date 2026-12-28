import { inspectPhoto } from "./photo-inspection.js";
import { videoPreview } from "./video-preview.js";
import { checks, groupAt, render, reveal, togglePhotos, updateStart } from "./photo-selection.js";

const get = id => document.getElementById(id);
const workspace = get("workspace");
const settings = get("settings");
const history = [];
const folderButtons = "[data-root], [data-browse], [data-open], #back";
let folder = {};
let retireVideo;
let revision = workspace.dataset.revision;
let acknowledgement = "Draft saved · " + get("status").dataset.modified;
let blocked = Number(workspace.dataset.blocked);
let proof = null;
const saveEffect = get("save-effect").textContent;
let intent = "save";
let dirty = false;
let busy = false;
let stopped = false;
let closing = false;
let failed = null;
let abandoning = false;
const mutations = new Set(["settings", "add", "remove", "decide"]);
let timer;
let nextAction;
let destination;
let folderRefusal;
let comparisonDue = false;
const pendingPicks = new Map();

function invalidate() {
  get("completed").textContent = "";
  proof = null;
  get("save-effect").textContent = intent === "copy" ? "Preview again to review the copy name." : saveEffect;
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
  get("save").disabled = pending || Boolean(hint) || !proof;
  if (get("suggest-copy")) get("suggest-copy").disabled = pending;
  updateStart(Boolean(folder.path), stopped || busy === "browse" || busy === "save");
  get("check").disabled = pending || !get("choices").querySelector("article");
  get("choices").ariaBusy = String(Boolean(busy));
  get("folder").ariaBusy = String(busy === "browse" || busy === "list_photos");
  navigationControls();
  // Inserting the listing below a running request can push Stop off screen.
  for (const play of workspace.querySelectorAll("[data-video], [data-video-preview] form button")) {
    play.disabled = stopped || busy === "list_photos";
  }
  // A concurrent write or preview can advance our own revision before its reply.
  for (const button of workspace.querySelectorAll("[data-inspect]")) {
    button.disabled = stopped || Boolean(busy);
  }
  for (const field of settings.elements) {
    if (field.type === "text") field.readOnly = stopped || busy === "save";
    else field.disabled = stopped || busy === "save";
  }
}

function describe({action, fields}) {
  const label = {settings: "Settings", add: "Add", remove: "Remove", decide: "Overlap choice"};
  const detail = fields.pick || fields.photo || fields.exact || fields.scope || fields.intent;
  const path = fields.path || get("group-" + fields.index)?.dataset.path;
  return [label[action], path, detail].filter(Boolean).join(" · ");
}

function message(text, target = "selection", retry = null, {expired, refusal, unavailable} = {}) {
  closing = false;
  if (destination) {
    destination = null;
    text = "Folder unchanged. Resolve this and open the folder again. " + text;
  }
  folderRefusal = refusal ? {action: refusal, reason: text} : null;
  if (failed) text = describe(failed) + " · " + text;
  get("waiting").textContent = mutations.has(nextAction?.action) ? "Waiting · " + describe(nextAction) : "";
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
  get("reload").hidden = !stopped || expired || unavailable;
  get("signin").hidden = !expired;
  get("manager").hidden = !stopped || expired;
  const selectionPending = pendingPicks.size || mutations.has(nextAction?.action) ||
    (failed && failed.action !== "settings");
  get("discard").hidden = stopped || !selectionPending;
  get("pending").hidden = !failed && !stopped;
  get("pending").textContent = stopped
    ? "Read only. Copy your changes before leaving or reloading. Pending changes may be lost."
    : "Stay and retry keeps pending changes. Leaving or reloading can lose them." +
      (selectionPending ? " Retry or discard before removing another choice. Discard keeps playback settings and the name." : "");
  showError();
}

function showError() {
  get("error").hidden = false;
  get("error").focus({preventScroll: true});
  get("error").scrollIntoView({block: "start", behavior: "instant"});
}

function stop({expired, unavailable, error = "Session unavailable."}) {
  stopped = true;
  get("folder").inert = false;
  for (const control of workspace.querySelectorAll("#folder input, #folder select, #folder button, #choices button:not([data-go]), #choices select")) {
    if (control.type === "text") control.readOnly = true;
    else control.disabled = true;
  }
  retireVideo?.();
  clearTimeout(timer);
  invalidate();
  get("status").textContent = "Saving stopped";
  if (expired) error += " Sign in and Resume. A backup only includes changes through its capture.";
  else if (!unavailable) error += " Check Drafts and saved presentations.";
  validate();
  const recovery = document.body.hasAttribute("data-local-login")
    ? " Copy pending edits before opening the latest draft."
    : " Compare this tab and reapply changes manually.";
  message(error + recovery, "selection", null, {expired, unavailable});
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
  const data = await response.json();
  if (!response.ok && !data.error) throw new Error("Unexpected editor response");
  return data;
}

async function uncertain(action) {
  const write = mutations.has(action) || action === "save";
  get("status").textContent = write ? "Checking save status…" : "Checking draft…";
  const unknown = write ? "Couldn’t confirm the save. " : "";
  try {
    const state = await post("status", {});
    if (stopped) return;
    if (state.revision === revision) {
      if (!write && !dirty && !pendingPicks.size) get("status").textContent = acknowledgement;
      if (action === "browse") return {error: "Couldn’t load the folder. Check the connection and try again."};
      if (action === "compare") return {error: "Couldn’t confirm overlap. Check the connection."};
      return {uncertain: true, error: unknown + "The draft still matched the last saved version when checked. Check the connection."};
    }
    if (state.expired || state.conflict) {
      return {...state, error: unknown + (state.error || "Session unavailable.")};
    }
  } catch {
    // No reliable acknowledgement. Never replay a possibly committed operation.
  }
  return {conflict: true, error: unknown + "Couldn’t check the draft. Check your connection and try again later."};
}

function problemLocation(action, fields, index) {
  const target = {
    browse: "path", list_photos: "list", settings: "playback",
    add: fields.exact ? "exact" : "selection",
  };
  const link = index == null ? target[action] : "group-" + index;
  // Failed mutations already name their pending operation and path.
  const path = index == null ? fields.path : get(link)?.dataset.path;
  return {link, prefix: path && !failed ? path + " · " : ""};
}

function problem(action, fields, data, write, fromListing) {
  if (action === "browse") data.error = "Folder unchanged. " + (data.error || "Session unavailable.");
  if (write) failed = {action, fields};
  if (data.expired || data.conflict) return stop(data);
  comparisonDue = false;
  if (!mutations.has(nextAction?.action)) nextAction = null;
  // A later check owns only its detail, not the refused folder's recovery.
  if (action === "compare" && folderRefusal) {
    closing = false;
    const reason = folderRefusal.action === "compare"
      ? "Folder unchanged. Please open the folder again."
      : folderRefusal.reason;
    get("reason").textContent = reason + " Overlap check failed. " + data.error;
    return showError();
  }
  if (write) {
    get("status").textContent = data.uncertain ? "Save unconfirmed" : "Changes not saved";
  }
  const retry = () => {
    folderRefusal = null;
    if (fromListing) {
      failed = null;
      get("error").hidden = true;
      return flushPick();
    }
    if (action === "settings") {
      dirty = false;
      fields = Object.fromEntries(new FormData(settings));
    }
    if (fields.exact) fields.exact = get("exact").value;
    run(action, fields);
  };
  if (action === "save") {
    invalidate();
    get("status").textContent = data.uncertain ? "Save unconfirmed" : acknowledgement;
    data.error += " Check the draft and preview again before saving.";
  }
  const {link, prefix} = problemLocation(action, fields, data.index);
  // Focusing the alert can immediately flush a pending settings edit.
  const refusal = action === "browse" || (destination && !write) ? action : null;
  message(prefix + data.error, link, action === "save" ? null : retry, {refusal});
}

function saved(data, action, fields) {
  revision = data.revision;
  blocked = data.blocked.length;
  render(data, folder);
  reconcilePicks();
  if (data.low) get("low").hidden = false;
  acknowledgement = "Draft saved · " + new Date(data.modified).toLocaleString();
  if (!dirty && !pendingPicks.size && !mutations.has(nextAction?.action)) get("status").textContent = acknowledgement;
  if (folderRefusal && action === "compare") {
    if (folderRefusal.action === "compare") {
      get("reason").textContent = "Folder unchanged. The first overlap check failed. The new check finished. Please open the folder again.";
      get("retry").hidden = true;
      get("retry").onclick = null;
    } else get("reason").textContent = folderRefusal.reason;
  }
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
    intent = data.recovery ? "copy" : "save";
    get("save").textContent = data.recovery ? "Save as copy" : "Save inactive";
    get("save-effect").textContent = data.recovery
      ? `Save as copy creates a separate inactive presentation named “${data.reviewed_name}” and removes this draft. The frame selection stays unchanged.`
      : saveEffect;
    get("result").innerHTML = data.preview;
    if (proof) {
      get("completed").textContent = "Preview ready. Review the samples before saving.";
      get("samples").focus({preventScroll: true});
      get("samples").scrollIntoView();
    }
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
    get("completed").textContent = "Folder opened.";
    get("location").focus();
  } else {
    const candidates = get("candidates");
    candidates.innerHTML = data.html;
    candidates.onclick = event => {
      const button = event.target.closest("[data-inspect]");
      if (button && !stopped) {
        const expected = revision;
        inspectPhoto(button, folder, expected, post, failure => {
          if (stopped || revision !== expected) return;
          stop(failure);
          get("inspection").addEventListener("close", showError, {once: true});
        });
      }
    };
    get("completed").textContent = "Photo listing ready.";
    candidates.hidden = false;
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
  if (!folderRefusal) get("error").hidden = true;
  get("discard").hidden = true;
  const write = mutations.has(action);
  if (write) get("status").textContent = "Saving…";
  if (action !== "browse" && action !== "list_photos" && action !== "save") invalidate();
  validate();
  const data = await submit(action, fields);
  if (stopped) return;
  busy = false;
  get("folder").inert = false;
  if (data.error || data.expired) problem(action, fields, data, write, fromListing);
  else if (data.url) {
    stopped = true;
    const destination = new URL(data.url, location.href);
    destination.searchParams.set("receipt", data.receipt);
    location.assign(destination);
    return;
  } else if (data.revision) {
    get("repeat").hidden = true;
    saved(data, action, fields);
    if (action === "compare" && !data.unresolved && !folderRefusal && !dirty && !pendingPicks.size) {
      get("completed").textContent = "Overlap check complete.";
    }
    comparisonDue = write && data.groups > 1 && !blocked;
  } else listing(data, action, fields);
  validate();
  drain();
}

// A response can sit in transit while another tab edits or signs out.
async function submit(action, fields) {
  try {
    const data = await post(action, fields);
    if (stopped || data.expired || data.conflict) return data;
    const expected = data.revision ?? revision;
    const current = await post("status", {}, expected);
    if (data.url && current.unavailable) return data;
    if (current.conflict || current.expired) return current;
    if (current.revision !== expected || data.url) throw new Error("Unverified result");
    return data;
  } catch {
    if (!stopped) return uncertain(action);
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
  } else if (destination) {
    const target = destination;
    destination = null;
    run("browse", target);
  }
}

function flush() {
  if (!dirty || busy || stopped || failed) return;
  clearTimeout(timer);
  dirty = false;
  run("settings", Object.fromEntries(new FormData(settings)));
}

get("result").addEventListener("click", event => {
  if (event.target.id !== "suggest-copy") return;
  const name = get("name");
  name.value = event.target.dataset.name;
  name.focus();
  name.dispatchEvent(new Event("input", { bubbles: true }));
});

settings.onsubmit = event => event.preventDefault();
settings.oninput = event => {
  if (stopped) return;
  dirty = true;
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
  if (failed || stopped) return showError();
  closing = true;
  validate();
  if (dirty) flush();
  else if (!busy) drain();
};
get("discard").onclick = () => {
  pendingPicks.clear();
  nextAction = null;
  checks(folder);
  if (failed?.action === "settings") {
    get("discard").hidden = true;
    get("waiting").textContent = "";
    get("pending").textContent = "Selection changes discarded. Stay and retry to save settings. Leaving can lose them.";
    return showError();
  }
  failed = null;
  get("error").hidden = true;
  if (!dirty) get("status").textContent = acknowledgement;
  validate();
  drain();
};
get("leave").onclick = () => {
  abandoning = true;
  stopped = true;
  location.assign(workspace.dataset.home);
};
function pendingEdits() {
  return !abandoning && (dirty || failed || pendingPicks.size || mutations.has(nextAction?.action) ||
    mutations.has(busy) || busy === "save");
}

// The kiosk sandbox suppresses browser confirmation dialogs. Keep this
// warning inside the editor, independent of emergency Return and expiry.
const departure = get("departure");
if (departure) {
  function warn(event) {
    if (!pendingEdits() || event.defaultPrevented) return;
    const link = event.target.closest("a[href]");
    if (event.type === "click" && (!link || link.hash)) return;
    event.preventDefault();
    departure.onclose = () => {
      if (departure.returnValue !== "leave") return;
      abandoning = true;
      if (link) location.assign(link.href);
      else event.target.requestSubmit();
    };
    departure.returnValue = "";
    departure.showModal();
  }
  document.addEventListener("click", warn);
  document.querySelector("header form")?.addEventListener("submit", warn);
}

window.addEventListener("beforeunload", event => {
  if (pendingEdits()) {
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
  if (event.persisted) {
    abandoning = false;
    stop({error: "This page was closed."});
    requestAnimationFrame(showError);
  }
});

function navigationControls() {
  const opening = Boolean(destination) || busy === "browse";
  const locked = opening || stopped || closing || busy === "save";
  get("path").readOnly = stopped;
  get("path").disabled = locked && !stopped;
  for (const control of workspace.querySelectorAll("#open button, #kind, " + folderButtons)) {
    control.disabled = locked || (control.id === "back" && !history.length);
  }
  get("close").disabled = opening || busy === "save";
  get("retry").disabled = Boolean(busy || destination);

  if (stopped) {
    get("busy").textContent = "";
    return;
  }
  const labels = {
    browse: "Opening folder…", list_photos: "Listing photos…", preview: "Previewing photos…",
    compare: "Checking overlap…", save: "Saving inactive…",
  };
  let progress = labels[busy] || "";
  if (destination) {
    const reason = {
      compare: "overlap check", list_photos: "photo list", preview: "preview",
    };
    progress = "Waiting for " + (reason[busy] || "draft changes") + " to open folder…";
  }
  if (get("busy").textContent !== progress) get("busy").textContent = progress;
}

// Keep the first destination stable across summary replacements and rapid picks.
function navigate(fields) {
  if (failed || stopped) return showError();
  if (destination || closing || busy === "browse" || busy === "save") return;
  if (folderRefusal) {
    folderRefusal = null;
    get("retry").onclick = null;
    get("error").hidden = true;
  }
  destination = fields;
  if (!busy) return drain();
  validate();
}

workspace.addEventListener("click", event => {
  const button = event.target.closest(folderButtons);
  if (!button) return;
  const data = button.dataset;
  const group = button.closest("article")?.dataset;
  if (data.root) return navigate({kind: get("kind").value, path: data.root});
  if (data.browse) return navigate({...folder, path: data.browse});
  if (data.open != null) return navigate({kind: group.kind, path: group.path});
  if (button.id === "back") return navigate({...history.at(-1), back: true});
});

get("open").onsubmit = event => {
  event.preventDefault();
  navigate({kind: get("kind").value, path: get("path").value});
};
workspace.addEventListener("submit", event => {
  event.preventDefault();
  if (stopped) return;
  if (failed && !(event.target.id === "lookup" && failed.fields.exact)) return showError();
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
    return showError();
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

workspace.addEventListener("click", event => {
  const button = event.target.closest("button");
  if (!button || stopped || (busy && busy !== "settings")) return;
  const data = button.dataset;
  const group = button.closest("article")?.dataset;
  if (failed) {
    if (data.remove != null || data.photo || button.id === "add-folder" || button.id === "list") showError();
    return;
  }
  if (data.remove != null) run("remove", {index: group.index});
  if (data.photo) run("remove", {index: group.index, photo: data.photo});
  if (button.id === "add-folder") run("add", {...folder, scope: get("scope").value});
  if (button.id === "check") run("compare");
  if (button.id === "preview") run("preview");
  if (button.id === "save") run("save", {proof, intent});
  if (button.id === "list") togglePhotos(() => run("list_photos", folder));
});
// Keep the rendered snapshot read-only until every edit and exit has a handler.
validate();
get("status").textContent = acknowledgement;
workspace.disabled = false;
