const $ = (id) => document.getElementById(id);
// A wrapping toolbar can change height even when the frame stays width-bound.
new ResizeObserver(([header]) => {
  $("preview").style.setProperty("--header", header.contentRect.height + "px");
}).observe($("previewHeader"));

export function preview(layers, trial, samples, video, pos, weather) {
  const [width, height] = $("target").value.split("×").map(Number);
  const root = $("canvas");
  $("view").style.setProperty("--ratio", width / height);
  Object.assign(root.style, {
    width: width + "px",
    height: height + "px",
    transform: "scale(" + $("view").getBoundingClientRect().width / width + ")",
  });
  root.replaceChildren();
  const paint = (trial?.layers || layers).map((l) => {
    const i = layers.findIndex((other) => other.widget === l.widget);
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
      body: l.widget?.configuration.body?.trim(),
      weather: ["weather", "headlines", "mapped_value"].includes(l.widget?.kind)
        ? weather.get(l.widget).value
        : null,
      configuration: l.widget?.configuration,
      reason: ["weather", "headlines", "mapped_value"].includes(l.widget?.kind)
        ? weather.get(l.widget).message +
          (l.widget.configuration.units
            ? " · °" + l.widget.configuration.units
            : "")
        : samples[i]?.reason,
      node: document.createElement("div"),
      cells,
    };
  });
  const states = SceneLayout.paint(root, paint, width, height);
  $("samples").replaceChildren(
    ...paint.map((l, i) => {
      const row = document.createElement("div");
      if (!l.widget) {
        // Reuse the mapped layer, including its stacking order for panel layouts.
        l.node.hidden = false;
        l.node.className = "empty-slot";
        l.node.style.background = "rgba(36, 82, 105, 0.8)";
        l.node.style.opacity = "1";
        l.node.style.fontSize = Math.min(width, height) * 0.08 + "px";
        l.node.textContent = String(i + 1);
        l.node.setAttribute("aria-hidden", "true");
      }
      const reason =
        l.kind === "web_view"
          ? "Isolated web placeholder"
          : !l.kind
            ? "Empty slot"
            : l.reason;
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
        (l.warning ? " · " + l.warning : "") +
        (covered
          ? l.kind === "video"
            ? " · Video hidden at target, omitted until next visit"
            : " · Obscured"
          : "");
      return row;
    }),
  );
  $("boxes").hidden = !!trial;
  return [width, height];
}
