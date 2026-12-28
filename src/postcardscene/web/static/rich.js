import { geometry } from "./rich-geometry.js";
import { autosave } from "./rich-save.js";
const $ = (id) => document.getElementById(id);
const editor = $("editor"),
  state = JSON.parse(editor.dataset.state),
  show = state.show;
const notify = (message) => ($("status").textContent = message);
const query = new URLSearchParams(location.search);
let index = Number(query.get("scene")) || 0,
  pos = Number(query.get("layer")) || 0;
if (!show.scenes[index]) index = 0;
const item = () => show.scenes[index],
  scene = () => item().scene,
  layers = () => scene().layers,
  layer = () => layers()[pos],
  widget = () => layer().widget;
if (!layer()) pos = 0;
let samples = [],
  ticket = 0,
  trial = null,
  video = null,
  proof;
const geometryTools = geometry({
  get: () => ({ layer: layer(), index: pos, layers: layers() }),
  select,
  draw,
  notify: (m) => ($("bounds").textContent = m),
  commit: (box) => {
    if (String(layer().box) !== String(box) || scene().layout !== "custom") {
      layer().box = box;
      scene().layout = "custom";
    }
    geometryTools.reset();
    save.changed();
    draw();
  },
});
const save = autosave(
  state,
  editor,
  notify,
  refresh,
  () => geometryTools.busy() || !!trial || !!editor.querySelector(":invalid"),
);
function button(text, active, action) {
  const b = document.createElement("button");
  b.className = "btn btn-theme";
  b.textContent = text;
  b.setAttribute("aria-pressed", active);
  b.onclick = action;
  return b;
}
function stop() {
  ticket++;
  if (video) {
    video.pause();
    video.removeAttribute("src");
    video.load();
    video = null;
  }
}
window.addEventListener("pagehide", stop);
function draw() {
  const [width, height] = $("target").value.split("×").map(Number);
  const root = $("canvas");
  $("view").style.aspectRatio = width + "/" + height;
  Object.assign(root.style, {
    width: width + "px",
    height: height + "px",
    transform: "scale(" + $("view").getBoundingClientRect().width / width + ")",
  });
  root.replaceChildren();
  const paint = (trial?.layers || layers()).map((l) => {
    const i = layers().findIndex((other) => other.widget === l.widget);
    const cells = (samples[i]?.samples || []).map((sample) => {
      const element = new Image();
      element.src = "data:image/jpeg;base64," + sample.photo;
      return { ...sample, element };
    });
    if (l.widget?.kind === "video" && video?.videoWidth && i === pos)
      cells.push({
        element: video,
        width: video.videoWidth,
        height: video.videoHeight,
      });
    return {
      ...l,
      kind: l.widget?.kind,
      body: l.widget?.configuration.body,
      node: document.createElement("div"),
      cells,
    };
  });
  const states = SceneLayout.paint(root, paint, width, height);
  $("samples").replaceChildren(
    ...paint.map((l, i) => {
      const row = document.createElement("div");
      const reason =
        l.kind === "web_view"
          ? "Isolated web placeholder"
          : !l.kind
            ? "Empty slot"
            : samples[i]?.reason;
      const covered = SceneLayout.covered(
        SceneLayout.map(l.box, width, height),
        paint
          .slice(i + 1)
          .filter((u) => u.widget && u.opacity === 100)
          .map((u) => SceneLayout.map(u.box, width, height)),
      );
      row.textContent =
        i +
        1 +
        " · " +
        (l.widget?.name || "Empty") +
        " · " +
        (reason || states[i]) +
        (covered
          ? l.kind === "video"
            ? " · Video hidden at target, omitted until next visit"
            : " · Obscured"
          : "");
      return row;
    }),
  );
  $("boxes").hidden = !!trial;
  if (!trial) geometryTools.render(width, height);
}
async function refresh() {
  if (save.pending() || trial) return;
  const current = ++ticket;
  try {
    const reply = await save.request("sample", { index });
    if (ticket === current && !save.pending()) {
      samples = reply.layers;
      draw();
    }
  } catch {
    if (ticket === current)
      $("samples").textContent = "Samples unavailable. Retry or sign in again.";
  }
}
function list() {
  $("scenes").replaceChildren(
    ...show.scenes.map(({ scene: s, key }, i) => {
      const timing = s.override || s.seconds;
      return button(
        i +
          1 +
          " · " +
          s.name +
          " · " +
          (timing
            ? timing + " s"
            : s.layers.some((l) => l.widget?.kind === "video")
              ? "EOF"
              : "Default") +
          (state.pending[key]
            ? " · " + state.pending[key]
            : s.layers.some((l) => !l.widget)
              ? " · Empty"
              : ""),
        i === index,
        () => {
          stop();
          samples = [];
          index = i;
          pos = 0;
          render();
          refresh();
        },
      );
    }),
  );
  $("earlier").disabled = index === 0;
  $("later").disabled = index === show.scenes.length - 1;
  $("addScene").disabled = show.scenes.length === 16;
}
function select(i) {
  if (trial || geometryTools.busy()) return;
  stop();
  pos = i;
  render();
}
function render() {
  list();
  const s = scene(),
    w = widget(),
    web = w?.kind === "web_view",
    text = w?.kind === "text_panel";
  const reason = state.pending[item().key];
  $("adoption").hidden = !reason;
  $("adoption").firstElementChild.textContent = reason || "";
  $("include").hidden = reason !== "Previously skipped";
  $("composition").disabled = !!reason;
  for (const id of ["seconds", "override", "transition", "sceneName"]) {
    $(id).disabled = !!reason || (id === "transition" && web);
    $(id).value = s[id === "sceneName" ? "name" : id] ?? "";
  }
  $("stack").replaceChildren(
    ...layers()
      .map((l, i) =>
        button(i + 1 + " · " + (l.widget?.name || "Empty"), i === pos, () =>
          select(i),
        ),
      )
      .reverse(),
  );
  $("forward").disabled = pos === layers().length - 1;
  $("backward").disabled = !pos;
  $("background").disabled = !w || text || web;
  $("add").disabled =
    web || (layers().length === 4 && layers().every((l) => l.widget));
  $("kind").value = w?.kind || "";
  $("content").hidden = !w;
  $("geometry").disabled = !!web;
  $("picks").replaceChildren();
  if (w) {
    $("widgetName").value = w.name;
    $("source").replaceChildren(
      new Option("Choose a saved Source", ""),
      ...state.sources
        .filter((s) => s.web === web)
        .map((s) => new Option(s.name, s.key)),
    );
    $("source").value = w.source || "";
    if (w.source && !$("source").value)
      $("source").add(
        new Option("Missing or changed · replace", w.source, true, true),
      );
    $("folder").hidden = text;
    $("bodyLabel").hidden = !text;
    $("audio").hidden = w.kind !== "video";
    $("photos").hidden = web || w.kind === "video";
    $("body").value = w.configuration.body || "";
    $("chosen").textContent = w.picks
      ? w.picks.length + " selected"
      : "Whole folder";
    $("sound").checked = w.configuration.audio_enabled ?? false;
    $("volume").value = w.configuration.volume ?? 50;
    $("fitLabel").hidden = web || text;
    $("fit").value = layer().fit || "contain";
    $("alpha").hidden = web;
    $("opacity").min = text ? 80 : 10;
    $("opacity").value = layer().opacity;
  }
  geometryTools.reset();
  draw();
}
function change(decision = {}) {
  stop();
  samples = [];
  save.changed(decision);
  render();
}
function insert() {
  if (show.scenes.length >= 16) {
    notify("Maximum 16 Scenes.");
    return false;
  }
  const s = structuredClone(state.blank);
  s.name = "Scene " + (show.scenes.length + 1);
  show.scenes.splice(++index, 0, { key: crypto.getRandomValues(new Uint32Array(4)).join("-"), scene: s });
  pos = 0;
  return true;
}
$("addScene").onclick = () => {
  if (insert()) change();
};
$("include").onclick = () => {
  const key = item().key;
  delete state.pending[key];
  change({ [key]: "include" });
};
$("removeScene").onclick = () => {
  if (!confirm("Remove this occurrence?")) return;
  const key = item().key,
    decision = state.pending[key] ? { [key]: "remove" } : {};
  delete state.pending[key];
  show.scenes.splice(index, 1);
  index = Math.max(0, index - 1);
  pos = 0;
  if (!show.scenes.length) {
    index = -1;
    insert();
  }
  change(decision);
};
for (const [id, delta] of [
  ["earlier", -1],
  ["later", 1],
])
  $(id).onclick = () => {
    show.scenes.splice(index + delta, 0, show.scenes.splice(index, 1)[0]);
    index += delta;
    change();
  };
function reorder(to) {
  layers().splice(to, 0, layers().splice(pos, 1)[0]);
  pos = to;
  scene().layout = "custom";
  change();
}
$("forward").onclick = () => reorder(pos + 1);
$("backward").onclick = () => reorder(pos - 1);
$("background").onclick = () => {
  layer().box = [...state.presets.single[0]];
  layer().fit = "cover";
  reorder(0);
};
$("remove").onclick = () => {
  layers().splice(pos, 1);
  pos = Math.max(0, pos - 1);
  if (!layers().length) layers().push(structuredClone(state.blank.layers[0]));
  scene().layout = "custom";
  change();
};
$("add").onclick = () => {
  let i = layers().findIndex((l) => !l.widget);
  if (i < 0) {
    i = layers().length;
    layers().push({
      box: [2500, 2500, 5000, 5000],
      widget: null,
      fit: "contain",
      opacity: 100,
    });
    scene().layout = "custom";
    pos = i;
    change();
  } else select(i);
  $("kind").focus();
};
function previewPreset() {
  const preset = $("preset").value,
    boxes = state.presets[preset],
    used = layers().filter((l) => l.widget);
  if (used.length > boxes.length)
    return notify("Remove extra Widgets before applying this layout.");
  if (used.some((l) => l.widget.kind === "web_view") && preset !== "single")
    return notify("Web pages need their own full-screen Scene.");
  trial = {
    layout: ["panel", "strip"].includes(preset) ? "custom" : preset,
    layers: boxes.map((box, i) => {
      const l = { ...(used[i] || state.blank.layers[0]), box: [...box] };
      if (preset === "panel" && !i && l.fit) l.fit = "cover";
      return l;
    }),
  };
  $("applyPreset").hidden = $("cancelPreset").hidden = false;
  draw();
}
$("tryPreset").onclick = previewPreset;
function endTrial() {
  trial = null;
  $("applyPreset").hidden = $("cancelPreset").hidden = true;
  draw();
}
$("cancelPreset").onclick = endTrial;
$("applyPreset").onclick = () => {
  Object.assign(scene(), trial);
  pos = 0;
  endTrial();
  change();
};
state.widgets.forEach((w, i) =>
  $("kind").add(new Option("Copy · " + w.name, String(i))),
);
function replace() {
  const value = $("kind").value;
  if (!value) return;
  const copied = state.widgets[value],
    kind = copied?.kind || value;
  if (
    kind === "web_view" &&
    (layers().length !== 1 ||
      scene().layout !== "single" ||
      scene().transition !== "cut")
  ) {
    if (
      !confirm(
        "Web pages need their own full-screen Scene. Add this page as a separate Scene?",
      ) ||
      !insert()
    )
      return;
  }
  const text = kind === "text_panel",
    web = kind === "web_view",
    old = widget();
  const config = text
    ? { body: "" }
    : kind === "video"
      ? { audio_enabled: false, volume: 50 }
      : {};
  layer().widget = copied
    ? structuredClone(copied)
    : {
        kind,
        name: $("kind").selectedOptions[0].text,
        configuration: config,
        source: null,
        picks: null,
      };
  const media = !text && !web;
  layer().fit = media
    ? (old && layer().fit) ||
      layer().widget.configuration.fit ||
      (kind === "photo_strip" ? "cover" : layer().fit || "contain")
    : null;
  layer().opacity = text
    ? 85
    : web || !old || old.kind === "text_panel"
      ? 100
      : layer().opacity;
  change();
}
$("replace").onclick = replace;
$("kind").onchange = () => {
  if (!widget()) replace();
};
$("mode").value = show.mode;
for (const id of [
  "name",
  "mode",
  "sceneName",
  "seconds",
  "override",
  "transition",
  "widgetName",
  "body",
  "volume",
  "sound",
  "fit",
  "opacity",
]) {
  const input = $(id);
  input.oninput = () => {
    if (!input.checkValidity()) {
      notify("Fix " + id + " before saving.");
      return;
    }
    const value = input.value;
    if (id === "name" || id === "mode") show[id] = value;
    else if (id === "sceneName") scene().name = value;
    else if (id === "widgetName") widget().name = value;
    else if (id === "body") widget().configuration.body = value;
    else if (id === "sound")
      widget().configuration.audio_enabled = input.checked;
    else if (id === "volume") widget().configuration.volume = Number(value);
    else if (id === "fit" || id === "opacity")
      layer()[id] = id === "fit" ? value : Number(value);
    else
      scene()[id] = id === "transition" ? value : value ? Number(value) : null;
    list();
    save.changed();
    draw();
  };
}
$("source").onchange = () => {
  widget().source = $("source").value || null;
  widget().picks = null;
  change();
};
$("whole").onclick = () => {
  if (!widget().picks || confirm("Replace picks with the whole folder?")) {
    widget().picks = null;
    change();
  }
};
$("pick").onclick = async () => {
  if (!(await save.flush())) return;
  const source = widget().source,
    current = ++ticket;
  const data = await save.request("picker", { source, index });
  if (current !== ticket || widget().source !== source) return;
  const nodes = data.names.map((name) => {
    const label = document.createElement("label"),
      check = document.createElement("input");
    check.type = "checkbox";
    check.checked = widget().picks?.includes(name) || false;
    check.onchange = () => {
      const picks = new Set(widget().picks || []);
      if (check.checked) picks.add(name);
      else picks.delete(name);
      if (!picks.size) {
        check.checked = true;
        return notify("Keep one pick or explicitly use the whole folder.");
      }
      widget().picks = [...picks];
      $("chosen").textContent = picks.size + " selected";
      samples = [];
      draw();
      save.changed();
    };
    label.append(check, " " + name);
    return label;
  });
  $("picks").replaceChildren(
    ...nodes,
    data.partial ? "Partial results" : nodes.length ? "" : "No photos found",
  );
};
$("newSource").onclick = async (e) => {
  e.preventDefault();
  if (!(await save.flush())) return;
  const path =
    widget().kind === "web_view"
      ? $("newSource").dataset.web
      : $("newSource").pathname;
  save.go(
    path +
      "?" +
      new URLSearchParams({
        draft: location.pathname.split("/").pop(),
        scene: index,
        layer: pos,
        revision: state.revision,
      }),
  );
};
$("target").onchange = draw;
$("refresh").onclick = refresh;
$("play").onclick = () => {
  if (scene().transition === "fade") SceneLayout.fade($("canvas"));
};
$("video").onclick = async () => {
  if (!(await save.flush())) return;
  stop();
  const current = ticket;
  const reply = await save.request("video", { index, position: pos });
  if (ticket !== current) return;
  video = document.createElement("video");
  video.muted = true;
  video.playsInline = true;
  video.onloadeddata = () => {
    if (ticket === current) draw();
  };
  video.onerror = () => {
    if (ticket === current)
      notify("Video sample unavailable. Check the Source.");
  };
  video.src = reply.url;
  await video.play();
};
$("review").onclick = async () => {
  if (!(await save.flush())) return;
  const version = save.version();
  const data = await save.request("review");
  if (version !== save.version()) return;
  proof = data.proof;
  $("confirmSave").hidden = false;
  $("confirmSave").querySelector("p").textContent =
    (state.original ? "Copy of " + state.original.join(" ") + " · " : "") +
    "Save " +
    show.name +
    " as a new inactive show with " +
    show.scenes.length +
    " Scenes? " +
    data.pending +
    " catalogs pending. Missing or offline media may be omitted.";
  $("save").focus();
};
for (const [id, action] of [
  ["save", "save"],
  ["deleteDraft", "delete"],
])
  $(id).onclick = async () => {
    if (action === "delete" && !confirm("Permanently delete this draft?"))
      return;
    if (!(await save.flush())) return;
    editor.disabled = true;
    try {
      save.go((await save.request(action, { proof })).url);
    } catch (e) {
      notify(e.message + " Check Presentations before retrying.");
      $("repair").hidden = false;
      $("retry").disabled = true;
    }
  };
window.addEventListener("unhandledrejection", (e) =>
  notify(e.reason.message || "Unable to continue. Reload or retry."),
);
for (const b of document.querySelectorAll("button:not([class])"))
  b.className = "btn btn-theme";
render();
editor.disabled = false;
notify("Draft loaded");
refresh();
