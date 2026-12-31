// Keep observations outside the editable graph. A pending read belongs to one UI generation.
export function snapshots(endpoint, csrf, draw) {
  const entries = new Map();
  let generation = 0,
    controller;
  function cancel() {
    generation++;
    controller?.abort();
    for (const [key, e] of entries) if (e.pending) entries.delete(key);
  }
  function clear() {
    cancel();
    for (const e of entries.values()) e.read?.(null);
    entries.clear();
  }
  window.addEventListener("pagehide", clear);
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) location.reload();
  });
  async function load(keys, force = false) {
    cancel();
    controller = new AbortController();
    const id = generation;
    await Promise.all(
      [...new Set(keys)].filter(Boolean).map(async (key) => {
        if (!force && entries.has(key)) return;
        entries.get(key)?.read?.(null);
        const e = { pending: true, message: "Checking saved data…" };
        entries.set(key, e);
        const start = performance.now();
        try {
          const response = await fetch(endpoint, {
            method: "POST",
            body: new URLSearchParams({
              op: "sample",
              csrf_token: csrf,
              binding: key,
            }),
            signal: AbortSignal.any([
              controller.signal,
              AbortSignal.timeout(3000),
            ]),
            redirect: "error",
          });
          const data = await response.json();
          if (id !== generation) return;
          if (!data.weather) {
            e.message =
              (["conflict", "review", "disabled"].includes(data.error)
                ? "Invalid binding · "
                : "Unavailable · ") +
              (data.message || data.reason || "Check Sources");
          } else {
            e.read = WeatherCard.reader((b) => {
              if (entries.get(key) !== e) return;
              e.value = b;
              e.message = b ? describe(b, data) : "Unavailable · expired";
              draw();
            });
            e.read(data, start);
          }
        } catch {
          if (id === generation)
            e.message = "Unavailable · check Sources or sign in again.";
        }
        if (id === generation) e.pending = false;
      }),
    );
    if (id === generation) draw();
    return id === generation;
  }
  function get(widget) {
    if (!widget.source)
      return {
        message: "Sample · choose a saved place",
        value: WeatherCard.sample(),
      };
    return entries.get(widget.source) || { message: "Checking saved data…" };
  }
  return { load, get, clear, cancel };
}
export function describe(b, data) {
  const day = b.daily?.[WeatherCard.today(b.zone)];
  return [
    b.place,
    b.stale ? "Stale" : "Fresh",
    b.supplier === "pirate" ? "Pirate Weather" : "Open-Meteo",
    b.backup && "Using backup",
    data.last,
    b.humidity == null && "Humidity missing",
    !b.condition && "Conditions unknown",
    b.zone_mismatch && "Daily boundaries differ",
    !day?.range && "No high/low",
    !day?.condition && "No daily condition",
  ]
    .filter(Boolean)
    .join(" · ");
}
export const weatherKeys = (layers) =>
  layers
    .filter((l) => l.widget?.kind === "weather")
    .map((l) => l.widget.source);
export function reviewCard(entry, scene, j, target, cache) {
  const layer = scene.layers[j],
    widget = layer.widget;
  const [width, height] = target.split("×").map(Number);
  const boxes = scene.layers.map((l) => SceneLayout.map(l.box, width, height));
  const content = document.createElement("div");
  entry.append(content);
  let previous;
  return () => {
    const { value, message } = cache.get(widget);
    const key = value || message;
    if (key === previous) return;
    previous = key;
    const l = { weather: value, configuration: widget.configuration };
    WeatherCard.paint(
      document.createElement("div"),
      l,
      boxes[j],
      Math.min(width, height),
      boxes.slice(j + 1),
    );
    content.textContent = [
      target,
      widget.configuration.units === "C" ? "°C" : "°F",
      message,
      l.warning,
      !value && "Weather alone may lead to the screensaver.",
    ]
      .filter(Boolean)
      .join(" · ");
  };
}
