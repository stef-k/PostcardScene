import { selectionSummary } from "./immich-selection.js";
import { remoteSamples } from "./immich-preview.js";
import { guided, sourceControls } from "./rich-sources.js";
import { showFolder } from "./rich-picker.js";
import { panelOptions } from "./panel-options.js";
import { snapshots, weatherKeys } from "./weather-preview.js";
import { preview } from "./rich-preview.js";
import { geometry, protectBounds } from "./rich-geometry.js";
import { ask, autosave } from "./rich-save.js";
const $ = (id) => document.getElementById(id);
const editor = $("editor"),
  state = JSON.parse(editor.dataset.state),
  show = state.show;
const notify = (message) => ($("status").textContent = message);
const query = new URLSearchParams(location.search);
let index = Number(query.get("scene")) || 0,
  pos = Number(query.get("layer")) || 0;
if (location.search) history.replaceState(null, "", location.pathname);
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
  video = null;
const geometryTools = geometry({
  get: () => ({ layer: layer(), index: pos, layers: layers() }),
  select,
  draw,
  released: () => save.flush(),
  notify: (m) => ($("bounds").textContent = m),
  commit: (box) => {
    if (String(layer().box) !== String(box)) {
      layer().box = box;
      scene().layout = "custom";
      save.changed();
    }
    geometryTools.reset();
    draw();
  },
});
const blockChange = protectBounds(editor, geometryTools.busy, notify);
const weather = snapshots(editor.dataset.weather, editor.dataset.csrf, draw);
const save = autosave(
  weather,
  state,
  editor,
  notify,
  refresh,
  openScene,
  () => geometryTools.busy() || !!trial || !!editor.querySelector(":invalid"),
  (i, j) => i === index && samples[j]?.warning,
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
  weather.cancel();
  ticket++;
  $("stopVideo").hidden = true;
  if (video) {
    video.pause();
    video.removeAttribute("src");
    video.load();
    video = null;
  }
}
window.addEventListener("pagehide", stop);
function draw() {
  const target = preview(layers(), trial, samples, video, pos, weather);
  if (!trial) geometryTools.render(...target);
}
async function refresh() {
  const end = performance.now() + 5000;
  if (save.pending() || trial || geometryTools.busy()) return;
  stop();
  weather.load(weatherKeys(layers()));
  const current = ++ticket;
  try {
    const reply = await save.request("sample", { index });
    if (ticket === current && !save.pending()) {
      samples = reply.layers;
      draw();
      await remoteSamples(
        editor,
        state.revision,
        layers(),
        index,
        samples,
        () => ticket === current && !save.pending(),
        draw,
        end,
      );
    }
  } catch {
    if (ticket === current)
      $("samples").textContent = "Samples unavailable. Retry or sign in again.";
  }
}
function openScene(i, layerIndex = 0) {
  stop();
  samples = [];
  index = i;
  pos = layerIndex;
  $("properties").scrollTop = 0;
  render();
  refresh();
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
        () => openScene(i),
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
  weather.load(weatherKeys(layers()));
  $("properties").scrollTop = 0;
  render();
}
let selectedKind;
function render() {
  list();
  const s = scene(),
    w = widget(),
    web = w?.kind === "web_view",
    text = w?.kind === "text_panel",
    panel = ["mapped_value", "headlines"].includes(w?.kind),
    forecast = panel || w?.kind === "weather";
  const reason = state.pending[item().key];
  $("adoption").hidden = !reason;
  $("adoption").firstElementChild.textContent = reason || "";
  $("include").hidden = reason !== "Previously skipped";
  $("composition").disabled = !!reason;
  for (const id of ["seconds", "override", "transition", "sceneName"]) {
    $(id).disabled = !!reason || (id === "transition" && web);
    $(id).value = s[id === "sceneName" ? "name" : id] ?? "";
  }
  $("layerNumber").textContent = pos + 1;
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
  $("background").disabled = !w || text || web || forecast;
  $("add").disabled =
    web || (layers().length === 4 && layers().every((l) => l.widget));
  selectedKind = w?.kind || "";
  $("kind").value = selectedKind;
  $("content").hidden = !w;
  $("geometry").disabled = !!web;
  $("picks").replaceChildren();
  if (w) {
    $("widgetName").value = w.name;
    $("source").replaceChildren(
      new Option("Choose a saved Source", ""),
      ...state.sources
        .filter((s) =>
          panel
            ? s.panel === w.kind
            : !s.panel && s.web === web && !!s.weather === forecast,
        )
        .map((s) => new Option(s.name, s.key)),
    );
    $("source").value = w.source || "";
    if (w.source && !$("source").value)
      $("source").add(
        new Option("Missing or changed · replace", w.source, true, true),
      );
    $("folder").hidden = text;
    $("newSource").textContent = forecast ? "Add Weather Source" : "Add Source";
    panelOptions(w, state, weather, change, draw);
    $("weatherOptions").hidden = panel || !forecast;
    if (forecast && !panel)
      for (const id of Object.keys(WeatherCard.defaults))
        $(id)[id === "units" ? "value" : "checked"] = w.configuration[id];
    $("bodyLabel").hidden = !text;
    $("audio").hidden = w.kind !== "video";
    const remote = "immich" in w.configuration;
    if ($("addImmich")) $("addImmich").hidden = web || forecast;
    $("remoteMedia").hidden = !remote;
    $("video").hidden = remote;
    $("remoteSummary").textContent = selectionSummary(w.configuration.immich);
    $("photos").hidden = remote || forecast || web || w.kind === "video";
    $("body").value = w.configuration.body || "";
    $("chosen").textContent = w.picks
      ? w.picks.length + " selected"
      : "Whole folder";
    $("sound").checked = w.configuration.audio_enabled ?? false;
    $("volume").value = w.configuration.volume ?? 50;
    $("fitLabel").hidden = web || text || forecast;
    $("fit").value = layer().fit || "contain";
    $("appearance").hidden = web;
    $("opacity").min = text || forecast ? 80 : 10;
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
  show.scenes.splice(++index, 0, {
    key: crypto.getRandomValues(new Uint32Array(4)).join("-"),
    scene: s,
  });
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
$("removeScene").onclick = async () => {
  if (!(await ask("Remove this occurrence?", "Remove Scene"))) return;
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
  stop();
  trial = {
    layout: ["panel", "strip"].includes(preset) ? "custom" : preset,
    layers: boxes.map((box, i) => {
      const l = { ...(used[i] || state.blank.layers[0]), box: [...box] };
      if (preset === "panel" && !i && l.fit) l.fit = "cover";
      return l;
    }),
  };
  $("applyPreset").hidden = $("cancelPreset").hidden = false;
  for (const node of editor.querySelectorAll("button,input,textarea,select,a"))
    node.inert = !["applyPreset", "cancelPreset", "target"].includes(node.id);
  $("applyPreset").focus();
  draw();
}
$("tryPreset").onclick = previewPreset;
function endTrial() {
  trial = null;
  for (const node of editor.querySelectorAll("[inert]")) node.inert = false;
  $("tryPreset").focus();
  queueMicrotask(save.flush);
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
async function replace() {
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
      !(await ask(
        "Web pages need their own full-screen Scene. Add this page as a separate Scene?",
        "Add separate Scene",
      )) ||
      !insert()
    )
      return;
  }
  const others = layers()
    .filter((l) => l !== layer())
    .map((l) => l.widget?.kind);
  if (kind === "video" && others.includes(kind))
    return notify(
      "Only one video per Scene. Replace or remove the other video.",
    );
  const stills = { image: 1, portrait_image_pair: 2, photo_strip: 3 };
  if ([...others, kind].reduce((n, k) => n + (stills[k] || 0), 0) > 4)
    return notify(
      "Maximum four photos. A pair counts as two and a strip as three.",
    );
  const text = kind === "text_panel",
    web = kind === "web_view",
    old = widget();
  const config =
    kind === "headlines"
      ? { second: null }
      : kind === "mapped_value"
        ? { mapping: null }
        : kind === "weather"
          ? { ...WeatherCard.defaults }
          : text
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
  const media =
    !text && !web && !["weather", "headlines", "mapped_value"].includes(kind);
  layer().fit = media
    ? (old && layer().fit) ||
      layer().widget.configuration.fit ||
      (kind === "photo_strip" ? "cover" : layer().fit || "contain")
    : null;
  layer().opacity =
    text || ["weather", "headlines", "mapped_value"].includes(kind)
      ? 85
      : web || !old || old.kind === "text_panel"
        ? 100
        : layer().opacity;
  change();
}
$("replace").onclick = replace;
$("kind").onchange = () => {
  if (blockChange($("kind"), selectedKind)) return;
  selectedKind = $("kind").value;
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
    else if (id === "body") widget().configuration.body = value.trim();
    else if (id === "sound")
      widget().configuration.audio_enabled = input.checked;
    else if (id === "volume") widget().configuration.volume = Number(value);
    else if (id === "fit" || id === "opacity")
      layer()[id] = id === "fit" ? value : Number(value);
    else
      scene()[id] = id === "transition" ? value : value ? Number(value) : null;
    stop();
    list();
    save.changed();
    draw();
  };
}
sourceControls(
  widget,
  change,
  save,
  blockChange,
  state,
  weather,
  () => index,
  () => pos,
);
$("pick").onclick = () => pick(null);
async function pick(folder) {
  if (!(await save.flush())) return;
  const source = widget().source,
    current = ++ticket;
  let data;
  try {
    data = await save.request("picker", { source, index, folder });
  } catch (error) {
    if (current === ticket) notify(error.message);
    return;
  }
  if (current !== ticket || widget().source !== source) return;
  showFolder(data, folder, pick, widget, notify, () => {
    samples = [];
    draw();
    save.changed();
  });
}
$("target").onchange = () => {
  $("confirmSave").hidden = true;
  weather.load(weatherKeys(layers()));
  draw();
};
$("refresh").onclick = () => {
  weather.clear();
  refresh();
};
for (const id of Object.keys(WeatherCard.defaults))
  $(id).onchange = () => {
    widget().configuration[id] = id === "units" ? $(id).value : $(id).checked;
    stop();
    save.changed();
    weather.load(weatherKeys(layers()));
    draw();
  };
$("play").onclick = () => {
  if (scene().transition === "fade") SceneLayout.fade($("canvas"));
};
$("stopVideo").onclick = () => {
  stop();
  draw();
};
$("video").onclick = async () => {
  if (!(await save.flush())) return;
  stop();
  const current = ticket;
  let reply;
  try {
    reply = await save.request("video", { index, position: pos });
  } catch {
    if (current === ticket)
      notify("No video sample. Check Source health and refresh the catalog.");
    return;
  }
  if (ticket !== current) return;
  $("stopVideo").hidden = false;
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
  try {
    await video.play();
  } catch {
    if (ticket === current) {
      stop();
      draw();
      notify("Unable to play this sample. Check the file or retry.");
    }
  }
};
window.addEventListener("unhandledrejection", (e) =>
  notify(e.reason.message || "Unable to continue. Reload or retry."),
);
for (const b of document.querySelectorAll("button:not([class])"))
  b.className = "btn btn-theme";
render();
guided(show, query);
editor.disabled = false;
notify("Draft loaded");
const returned = query.get("weather");
const fromImmich = query.get("immich");
if (
  fromImmich &&
  widget() &&
  state.sources.some((s) => s.immich && s.key === fromImmich)
) {
  $("source").value = fromImmich;
  $("source").dispatchEvent(new Event("change"));
  $("browseImmich").focus();
}
if (
  returned &&
  widget() &&
  state.sources.some(
    (s) =>
      (s.panel === widget().kind ||
        (s.weather && widget().kind === "weather")) &&
      s.key === returned,
  )
) {
  if (widget().kind === "headlines" && widget().source)
    widget().configuration.second = returned;
  else widget().source = returned;
  change();
} else refresh();
