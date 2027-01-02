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
    interval,
    sampled = "";
  const cache = new Map(),
    pending = new Set();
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
          : data?.content
            ? "Unavailable · check the field or feed in Sources"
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
      rows: rows.map((r) => {
        const packet = cache.get(r.binding);
        if (!packet?.content) return { ...r, packet };
        const item =
          r.kind === "feed"
            ? packet.content.titles[0]
            : packet.content.values[r.options.mapping];
        return {
          ...r,
          packet:
            item && !item.error
              ? {
                  ...packet,
                  weather: { panel: true, credit: packet.credit, ...item },
                }
              : null,
        };
      }),
    });
    $("sample-time").textContent = sampled + " · " + settings.zone;
  }
  new ResizeObserver(draw).observe(wrapper);
  function invalidate() {
    generation++;
    controller?.abort();
    pending.clear();
    for (const key of cache.keys())
      if (!rows.some((r) => r.binding === key)) cache.delete(key);
    draw();
  }
  function stop() {
    generation++;
    controller?.abort();
    pending.clear();
    clearInterval(interval);
    surface.clear();
    cache.clear();
    $("omissions").textContent = sampled = $("sample-time").textContent = "";
    for (const state of document.querySelectorAll("[id^=observation-]"))
      state.textContent = "Preview to check availability.";
  }
  async function sample(id, start, signal) {
    let reply;
    try {
      reply = await post("sample", { bindings: [...pending].join(" ") }, signal);
    } catch {
      if (id !== generation) return;
      close();
      block("Preview stopped. Check your session and reload.");
      return;
    }
    if (id !== generation) return;
    if (["conflict", "expired"].includes(reply.error)) {
      close();
      block("Settings or access changed. Reload before saving.");
      return;
    }
    if (performance.now() - start >= 1000) return;
    if (reply.zone) settings.zone = reply.zone;
    for (const binding of pending) {
      const data = reply.packets?.[binding] || reply;
      if (!data.weather && !data.content) {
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
      cache.set(binding, { ...data, checkedAt: start });
    }
    pending.clear();
    sampled =
      "Sampled " +
      new Date().toLocaleTimeString("en-GB", { timeZone: settings.zone });
    draw();
  }
  function poll() {
    controller?.abort();
    controller = new AbortController();
    const id = ++generation,
      start = performance.now();
    // Expire the entire previous round before accepting a new batch.
    for (const binding of pending)
      cache.set(binding, { message: "Unavailable · check overdue" });
    if (pending.size) draw();
    pending.clear();
    for (const row of rows) if (row.binding) pending.add(row.binding);
    sample(id, start, controller.signal);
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
