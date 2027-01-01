import { chooseImmich } from "./immich-picker.js";
import { ask } from "./rich-save.js";
const $ = (id) => document.getElementById(id);
export function sourceControls(
  widget,
  change,
  save,
  blockChange,
  state,
  weather,
  index,
  pos,
) {
  $("source").onchange = async () => {
    if (blockChange($("source"), widget().source || "")) return;
    if (
      (widget().picks || widget().configuration.immich) &&
      !(await ask(
        "Change Source and clear the current media selection?",
        "Change Source",
      ))
    ) {
      $("source").value = widget().source;
      return;
    }
    widget().source = $("source").value || null;
    delete widget().configuration.immich;
    if (state.sources.some((s) => s.immich && s.key === widget().source))
      widget().configuration.immich = null;
    if (widget().kind === "mapped_value") widget().configuration.mapping = null;
    if (
      widget().kind === "headlines" &&
      widget().configuration.second === widget().source
    )
      widget().configuration.second = null;
    if (["weather", "headlines", "mapped_value"].includes(widget().kind))
      weather.clear();
    widget().picks = null;
    change();
  };
  $("whole").onclick = async () => {
    if (
      !widget().picks ||
      (await ask("Replace picks with the whole folder?", "Use whole folder"))
    ) {
      widget().picks = null;
      change();
    }
  };
  $("browseImmich").onclick = async () => {
    if (!(await save.flush())) return;
    chooseImmich(widget(), (selection) => {
      widget().configuration.immich = selection;
      change();
    });
  };
  if ($("addImmich")) $("addImmich").onclick = addSource;
  $("newSource").onclick = addSource;
  async function addSource(e) {
    const immich = e.currentTarget === $("addImmich");
    e.preventDefault();
    if (!(await save.flush())) return;
    const path = immich
      ? $("addImmich").pathname
      : ["headlines", "mapped_value"].includes(widget().kind)
        ? $("newSource").dataset[widget().kind]
        : widget().kind === "weather"
          ? $("newSource").dataset.weather
          : widget().kind === "web_view"
            ? $("newSource").dataset.web
            : $("newSource").pathname;
    save.go(
      path +
        "?" +
        new URLSearchParams({
          draft: location.pathname.split("/").pop(),
          scene: index(),
          layer: pos(),
          revision: state.revision,
          guided: $("simple").hidden ? "" : "immich",
        }),
    );
  }
}

export function guided(show, query) {
  const scene = show.scenes[0].scene;
  if (
    query.get("guided") !== "immich" ||
    show.scenes.length !== 1 ||
    scene.layout !== "single" ||
    scene.layers[0].widget?.kind !== "image"
  )
    return;
  const panel = $("simple");
  panel.hidden = false;
  $("editor").classList.add("guided");
  $("advanced").onclick = () => {
    $("editor").classList.remove("guided");
    panel.hidden = true;
    $("kind").focus();
  };
}

export function resumeSource(query, state, widget, change, refresh) {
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
    else {
      widget().source = returned;
      if (widget().kind === "mapped_value")
        widget().configuration.mapping = null;
    }
    change();
  } else refresh();
}
