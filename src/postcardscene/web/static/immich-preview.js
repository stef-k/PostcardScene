import { availability } from "./immich-selection.js";
const counts = { image: 1, portrait_image_pair: 2, photo_strip: 3 };
async function sample(editor, fields, current, end) {
  async function send(op, data) {
    const response = await fetch(editor.dataset.weather, {
      method: "POST",
      body: new URLSearchParams({
        csrf_token: editor.dataset.csrf,
        op,
        ...data,
      }),
      redirect: "error",
      signal: AbortSignal.timeout(
        Math.max(1, Math.floor(end - performance.now())),
      ),
    });
    return response.json();
  }
  let reply = await send("preview", fields);
  const handle = reply.handle;
  if (!handle) return reply;
  while (current() && performance.now() < end) {
    await new Promise((resolve) => setTimeout(resolve, 150));
    if (!current()) break;
    reply = await send("poll", { handle });
    if (reply.reason !== "testing") return reply;
  }
  send("cancel", { handle }).catch(() => {});
  return {};
}

export async function remoteSamples(
  editor,
  version,
  layers,
  scene,
  samples,
  current,
  draw,
  end,
) {
  let remaining = 4;
  const order = layers
    .map((l, i) => i)
    .sort(
      (a, b) =>
        Number(layers[a].widget?.kind === "video") -
        Number(layers[b].widget?.kind === "video"),
    );
  for (const position of order) {
    const widget = layers[position].widget;
    const count = counts[widget?.kind] || Number(widget?.kind === "video");
    remaining -= count;
    if (!widget?.configuration.immich) continue;
    if (!current()) return;
    const result = { samples: [], reason: "Loading Immich sample…" };
    samples[position] = result;
    if (remaining < 0) {
      result.reason = "Video · poster omitted (sample limit)";
      draw();
      continue;
    }
    const fields = {
      instance: widget.source.slice(0, 64),
      revision: widget.source.slice(64),
      draft: location.pathname.split("/").pop(),
      version,
      scene,
      position,
    };
    for (let cell = 0; cell < count; cell++) {
      const started = performance.now();
      let reply = {};
      if (started < end) {
        try {
          reply = await sample(editor, { ...fields, cell }, current, end);
        } catch {}
      }
      if (!current()) return;
      const warning = availability(widget.configuration.immich, reply);
      if (warning) result.warning = warning;
      if (!reply.photo || performance.now() >= end) {
        result.reason =
          (result.samples.length ? "Partial sample · " : "") +
          (performance.now() >= end
            ? "Sample timed out"
            : warning || reply.message || "Immich sample unavailable");
        if (result.warning && !warning) result.reason += " · " + result.warning;
        break;
      }
      result.samples.push(reply);
      result.reason = [warning, "Immich sample · reduced detail"]
        .filter(Boolean)
        .join(" · ");
      setTimeout(
        () => {
          if (samples[position] !== result || !result.samples.length) return;
          result.samples = [];
          result.reason = "Immich sample expired";
          result.warning = "";
          draw();
        },
        Math.max(0, reply.remaining * 1000 - (performance.now() - started)),
      );
    }
    draw();
  }
}
