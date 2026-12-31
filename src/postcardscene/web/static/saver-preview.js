import { describe } from "./weather-preview.js";

export function preview(rows, settings, post, block) {
  const $ = (id) => document.getElementById(id);
  const wrapper = $("motion"),
    frame = wrapper.firstElementChild,
    group = document.createElement("div");
  frame.firstElementChild.append(group);
  Object.assign(frame.style, {
    transformOrigin: "top left",
    background: "black",
    colorScheme: "dark",
  });
  Object.assign(group.parentNode.style, { position: "absolute", inset: "7%" });
  const surface = Utility.mount(group, report);
  let generation = 0,
    controller,
    base = 0,
    interval,
    cache = new Map(),
    sampled = "";
  function report(notes, live) {
    $("omissions").textContent = notes
      .map((n, i) => n && (i < rows.length ? "Row " + (i + 1) + " · " : "") + n)
      .filter(Boolean)
      .join(" ");
    live.forEach((row, i) => {
      if (!row.binding) return;
      const data = cache.get(row.binding);
      const state = $("observation-" + i);
      if (!state) return;
      state.textContent = row.weather
        ? describe(row.weather, data)
        : data?.weather
          ? "Unavailable · expired or check overdue"
          : data?.message || "Checking local cache…";
    });
  }
  function draw() {
    if ($("projection").hidden || document.hidden) return;
    const [w, h] = $("target").value.split("×").map(Number);
    Object.assign(wrapper.style, { aspectRatio: w + "/" + h });
    Object.assign(frame.style, {
      width: w + "px",
      height: h + "px",
      scale: wrapper.clientWidth / w,
    });
    surface.show({
      w,
      h,
      zone: settings.zone,
      base,
      rows: rows.map((r) => ({ ...r, packet: cache.get(r.binding) })),
    });
    $("sample-time").textContent = sampled + " · " + settings.zone;
  }
  new ResizeObserver(draw).observe(wrapper);
  function invalidate() {
    generation++;
    controller?.abort();
    for (const key of cache.keys())
      if (!rows.some((r) => r.binding === key)) cache.delete(key);
    draw();
  }
  function stop() {
    generation++;
    controller?.abort();
    clearInterval(interval);
    surface.clear();
    cache.clear();
    $("omissions").textContent = sampled = $("sample-time").textContent = "";
    for (const state of document.querySelectorAll("[id^=observation-]"))
      state.textContent = "Preview to check availability.";
  }
  async function poll() {
    controller?.abort();
    controller = new AbortController();
    const id = ++generation,
      start = performance.now();
    const keys = [...new Set(rows.map((r) => r.binding).filter(Boolean))];
    if (!keys.length) keys.push("");
    const next = new Map();
    await Promise.all(
      keys.map(async (binding) => {
        try {
          const data = await post("sample", { binding }, controller.signal);
          if (id !== generation) return;
          if (["conflict", "expired"].includes(data.error)) {
            close();
            block("Settings or access changed. Reload before saving.");
            return;
          }
          if (data.zone) settings.zone = data.zone;
          if (!data.weather) {
            data.message =
              "Unavailable · " +
              (data.reason === "auth"
                ? "access refused"
                : data.success
                  ? "expired"
                  : data.error === "pending" || data.reason === "pending"
                    ? "waiting for first observation"
                    : data.message || "check Sources");
          }
          next.set(binding, data);
        } catch {
          if (id !== generation) return;
          close();
          block("Preview stopped. Check your session and reload.");
        }
      }),
    );
    if (id !== generation) return;
    base = start;
    cache = next;
    sampled =
      "Sampled " +
      new Date().toLocaleTimeString("en-GB", { timeZone: settings.zone });
    draw();
  }
  function pause(paused) {
    if (paused) surface.motion.pause();
    else surface.motion.play();
    $("pause").textContent = paused ? "Resume motion" : "Pause motion";
  }
  function start() {
    if ($("projection").hidden || document.hidden) return;
    clearInterval(interval);
    poll();
    interval = setInterval(poll, 1000);
  }
  function close() {
    stop();
    $("projection").hidden = true;
    $("preview").hidden = false;
    $("preview").focus();
  }
  $("preview").onclick = () => {
    $("projection").hidden = false;
    $("preview").hidden = true;
    surface.motion.currentTime = 0;
    pause(matchMedia("(prefers-reduced-motion: reduce)").matches);
    $("target").focus();
    draw();
    start();
  };
  $("pause").onclick = () => pause(surface.motion.playState !== "paused");
  $("close-preview").onclick = close;
  $("target").onchange = invalidate;
  document.addEventListener("visibilitychange", () =>
    document.hidden ? stop() : start(),
  );
  addEventListener("pagehide", stop);
  addEventListener("pageshow", (e) => {
    if (e.persisted) location.reload();
  });
  return invalidate;
}
