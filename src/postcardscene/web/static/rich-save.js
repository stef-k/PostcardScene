import { selectionSummary } from "./immich-selection.js";
import { weatherKeys, reviewCard } from "./weather-preview.js";
export function ask(question, action) {
  const dialog = document.getElementById("decision");
  dialog.querySelector("p").textContent = question;
  dialog.querySelector('[value="accept"]').textContent = action;
  dialog.returnValue = "";
  return new Promise((resolve) => {
    dialog.onclose = () => resolve(dialog.returnValue === "accept");
    dialog.showModal();
    dialog.querySelector('[value="cancel"]').focus();
  });
}

// Sample every literal at the current target, including unvisited Scenes.
// Never reuse results from a previous target, trial layout or edit.
function textCheck(layer, target) {
  const [width, height] = target.split("×").map(Number);
  const [, , w, h] = SceneLayout.map(layer.box, width, height);
  const panel = document.createElement("div");
  panel.style.visibility = "hidden";
  panel.style.position = "fixed";
  document.body.append(panel);
  try {
    return SceneLayout.text(
      panel,
      layer.widget.configuration.body.trim(),
      w,
      h,
      Math.min(width, height),
    );
  } finally {
    panel.remove();
  }
}

export function autosave(
  weather,
  state,
  editor,
  notify,
  refresh,
  openScene,
  blocked,
  sampleWarning,
) {
  const el = (id) => document.getElementById(id);
  let timer,
    writing,
    dirty = false,
    failed = false,
    leave = false,
    version = 0;
  let decisions = {};
  async function request(action, fields = {}) {
    const response = await fetch(location.pathname, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": editor.dataset.csrf,
      },
      body: JSON.stringify({ action, revision: state.revision, ...fields }),
    });
    if (response.redirected) throw new Error("Sign in and reopen the draft.");
    if (response.status === 413) throw new Error("Reduce the draft to 4 MiB.");
    const data = await response.json();
    if (!response.ok || data.error)
      throw new Error(data.error || "Sign in again or reload.");
    return data;
  }
  async function send() {
    const current = version;
    const sent = decisions;
    decisions = {};
    try {
      const data = await request("update", {
        show: state.show,
        decisions: sent,
      });
      if (!data.revision) throw new Error("Missing acknowledgment.");
      state.revision = data.revision;
      if (current === version) {
        dirty = false;
        notify(
          "Draft saved · " +
            data.modified +
            (data.warning ? " · Storage low" : ""),
        );
        refresh();
      }
    } catch (error) {
      failed = true;
      decisions = { ...sent, ...decisions };
      notify("Checking save status");
      let same = false;
      try {
        const reply = await fetch(location.pathname + "?status=1");
        same = (await reply.json()).revision === state.revision;
      } catch {}
      el("repair").hidden = false;
      el("retry").disabled = !same;
      notify(
        same
          ? "Changes not saved. " + error.message
          : "Save uncertain or another tab changed the draft. Reload before editing.",
      );
    }
  }
  async function flush() {
    clearTimeout(timer);
    if (blocked()) return false;
    while (dirty && !failed && !blocked()) {
      if (!writing)
        writing = send().finally(() => {
          writing = null;
        });
      await writing;
    }
    return !failed && !dirty && !blocked();
  }
  function changed(decision = {}) {
    Object.assign(decisions, decision);
    dirty = true;
    version++;
    clearTimeout(timer);
    el("confirmSave").hidden = true;
    if (!failed) {
      notify("Saving…");
      timer = setTimeout(flush, 350);
    }
  }
  function go(url) {
    leave = true;
    location.assign(url);
  }
  el("retry").onclick = () => {
    failed = false;
    el("repair").hidden = true;
    flush();
  };
  el("discard").onclick = () => {
    leave = true;
    location.reload();
  };
  el("closeDraft").onclick = async () => {
    if (await flush()) go(editor.dataset.home);
  };
  window.onbeforeunload = (e) => {
    if (!leave && (dirty || blocked())) {
      e.preventDefault();
      e.returnValue = true;
    }
  };
  editor.addEventListener("focusout", (e) => {
    if (e.target.matches("input,textarea") && dirty) flush();
  });
  const $ = el;
  let proof,
    reviewId = 0;
  $("review").onclick = async () => {
    if (!(await flush())) return;
    const id = ++reviewId;
    const reviewed = version;
    const target = $("target").value;
    $("confirmSave").hidden = true;
    const data = await request("review");
    if (reviewed !== version || id !== reviewId || target !== $("target").value)
      return;
    proof = data.proof;
    if (
      !(await weather.load(
        state.show.scenes.flatMap(({ scene }) => weatherKeys(scene.layers)),
        true,
      )) ||
      id !== reviewId ||
      reviewed !== version ||
      target !== $("target").value
    )
      return;
    showReview(state, data, openScene, weather, sampleWarning);
  };
  for (const [id, action] of [
    ["save", "save"],
    ["deleteDraft", "delete"],
  ])
    $(id).onclick = async () => {
      if (
        action === "delete" &&
        !(await ask("Permanently delete this draft?", "Delete draft"))
      )
        return;
      if (!(await flush())) return;
      editor.disabled = true;
      try {
        go((await request(action, action === "save" ? { proof } : {})).url);
      } catch (e) {
        notify(e.message + " Check Presentations before retrying.");
        $("repair").hidden = false;
        $("retry").disabled = true;
      }
    };
  return {
    request,
    changed,
    flush,
    go,
    pending: () => dirty,
  };
}

function showReview(state, data, openScene, weather, sampleWarning) {
  const $ = (id) => document.getElementById(id);
  const show = state.show;
  const target = $("target").value;
  let checkedText = false;
  $("confirmSave").querySelector("p").textContent =
    (state.original ? "Copy of " + state.original.join(" ") + " · " : "") +
    "Save " +
    show.name +
    " as a new inactive show with " +
    show.scenes.length +
    (show.scenes.length === 1 ? " Scene? " : " Scenes? ") +
    data.pending +
    " catalogs pending. Missing or offline media may be omitted.";
  const list = $("confirmSave").querySelector("ol");
  list.replaceChildren();
  show.scenes.forEach(({ scene }, i) => {
    const row = document.createElement("li");
    const jump = document.createElement("button");
    jump.className = "btn btn-theme";
    jump.textContent = scene.name;
    jump.onclick = () => {
      openScene(i);
      $("preview").scrollIntoView();
    };
    row.append(
      jump,
      " · " +
        (scene.override || scene.seconds || "Inherited") +
        " · " +
        scene.transition,
    );
    scene.layers.forEach((layer, j) => {
      const { widget, opacity, fit } = layer;
      const entry = document.createElement("div");
      entry.textContent = [
        widget.name,
        widget.kind,
        fit,
        opacity + "%",
        widget.configuration.immich &&
          selectionSummary(widget.configuration.immich),
        widget.configuration.immich && sampleWarning(i, j),
        data.summaries[i][j],
      ]
        .filter(Boolean)
        .join(" · ");
      if (["weather", "headlines", "mapped_value"].includes(widget.kind)) {
        checkedText = true;
        const update = reviewCard(entry, scene, j, target, weather);
        update();
        const timer = setInterval(() => {
          if (!entry.isConnected || $("confirmSave").hidden)
            clearInterval(timer);
          else update();
        }, 1000);
      }
      if (widget.kind === "text_panel") {
        checkedText = true;
        const result = textCheck(layer, target);
        const edit = document.createElement("button");
        edit.className = "btn btn-theme";
        edit.textContent = "Edit layer " + (j + 1);
        edit.onclick = () => {
          openScene(i, j);
          $("body").focus();
        };
        const status = document.createElement("strong");
        status.textContent =
          target + " sample · " + (result === "ready" ? "fits" : result);
        if (result !== "ready") status.className = "text-warning-emphasis";
        entry.append(document.createElement("br"), status, " ", edit);
      }
      row.append(entry);
    });
    list.append(row);
  });
  if (checkedText)
    $("confirmSave")
      .querySelector("p")
      .append(" Other screen sizes and live playback are unchecked.");
  $("confirmSave").hidden = false;
  $("confirmSave").focus();
  $("confirmSave").scrollIntoView();
}
