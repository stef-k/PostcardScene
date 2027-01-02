// Runs inside the trusted video controller closure. No text enters markup.
const root = document.querySelector("main");
const layers = plan.layers.map((layer) => ({
  ...layer,
  node: document.createElement("section"),
  cells: [],
}));
const movie = layers.find((l) => l.kind === "video");
let settled = false,
  states = [],
  detached = false,
  animation,
  visible = false;
let jobs = 0;
function detach() {
  retired = true;
  pause();
  audioVolume = null;
  video.removeAttribute("src");
  video.load();
  video.remove();
  if (movie) {
    movie.cells = [];
    movie.node.hidden = true;
  }
  return verifyRemoval();
}
function verifyRemoval() {
  // Chrome retains currentSrc after load(). Require an empty resource selection.
  detached =
    retired &&
    video.muted &&
    video.paused &&
    !video.isConnected &&
    !video.hasAttribute("src") &&
    video.networkState === video.NETWORK_EMPTY &&
    video.readyState === video.HAVE_NOTHING;
  return detached;
}
function layout(update = false) {
  if (!innerWidth || !innerHeight) {
    pause();
    root.hidden = true;
    return;
  }
  root.hidden = false;
  states = SceneLayout.paint(root, layers, innerWidth, innerHeight, update);
  if (movie && !retired && states[layers.indexOf(movie)] === "covered")
    detach();
}
const readers = layers.map(
  (layer) =>
    ["weather", "headlines", "mapped_value"].includes(layer.kind) &&
    WeatherCard.reader((b) => {
      layer.weather = b;
      if (settled) layout(true);
    }),
);
function revoke(layer) {
  // Incremental weather layouts otherwise retain the last painted media node.
  layer.node.replaceChildren();
  layer.previousState = "unavailable";
  layer.enabled = false;
  layer.cells = [];
  if (layer === movie) detach();
  if (settled) layout(true);
}
window.postcardWeather = (packets, base) => {
  if (packets.leases) {
    for (const [i, seconds] of Object.entries(packets.leases)) {
      const layer = layers[i];
      if (!layer.remote || !layer.enabled) continue;
      clearTimeout(layer.timer);
      const left = base + seconds * 1000 - performance.now();
      if (left <= 0) revoke(layer);
      else layer.timer = setTimeout(() => revoke(layer), left);
    }
    return true;
  }
  for (const [index, packet] of Object.entries(packets))
    readers[index](packet && { ...packet, remaining: Math.min(2, packet.remaining) }, base);
  return true;
};
function settle() {
  if (settled) return;
  settled = true;
  for (const layer of layers) {
    layer.cells = layer.cells.filter(Boolean);
    if (
      layer.kind === "portrait_image_pair" &&
      layer.cells.length !== layer.assets.length
    )
      layer.cells = [];
  }
  if (
    movie &&
    frames &&
    video.paused &&
    video.muted &&
    !video.error &&
    video.readyState >= 2
  ) {
    movie.cells = [
      { element: video, width: video.videoWidth, height: video.videoHeight },
    ];
  } else detach();
  layout();
}
function finish() {
  if (!--jobs) settle();
}
function load(layer, asset, i) {
  jobs++;
  const img = new Image();
  img.src = asset.path;
  const timeout = setTimeout(() => img.removeAttribute("src"), 3000);
  img
    .decode()
    .then(() => {
      if (
        !settled &&
        img.naturalWidth === asset.width &&
        img.naturalHeight === asset.height
      )
        layer.cells[i] = { ...asset, element: img };
    })
    .catch(() => {})
    .finally(() => {
      clearTimeout(timeout);
      finish();
    });
}
for (const layer of layers)
  layer.assets.forEach((asset, i) => load(layer, asset, i));
if (movie && movie.enabled) {
  jobs++;
  video.muted = true;
  // Chrome may acknowledge a frame before it updates readyState to HAVE_CURRENT_DATA.
  let pending = true;
  function ready() {
    if (pending && (video.error || (frames > 0 && video.readyState >= 2))) {
      pending = false;
      finish();
    }
  }
  video.requestVideoFrameCallback((time, data) => {
    frame(time, data);
    ready();
  });
  video.addEventListener("loadeddata", ready, { once: true });
  video.addEventListener("error", ready, { once: true });
  video.src = "media";
}
if (!jobs) settle();
setTimeout(settle, plan.ms);
function quality(layer) {
  if (!layer.cells[0]?.rendition) return null;
  const kinds = new Set(layer.cells.map((cell) => cell.rendition));
  const source = kinds.has("preview")
    ? "preview"
    : kinds.size === 1
      ? layer.cells[0].rendition
      : "mixed";
  return (
    source + (layer.cells.some((cell) => cell.upscaled) ? "_upscaled" : "")
  );
}
window.postcardScene = (action) => {
  if (action === "settle") settle();
  if (action === "detach" && !retired) {
    detach();
    layout();
  }
  if (retired) verifyRemoval();
  if (action === "pause") animation?.finish();
  return {
    settled: settled && (!retired || detached),
    detached,
    retired,
    states,
    visible,
    quality: layers.map(quality),
    ids: layers.map((l) => l.cells.map((c) => c.path || "video")),
  };
};
const readyToPublish = () =>
  settled &&
  !root.hidden &&
  states.some((s) => s === "ready" || s === "truncated") &&
  (retired
    ? detached
    : video.paused && video.muted && !video.error && video.readyState >= 2);
new MutationObserver(() => {
  if (!document.body.hasAttribute("data-prepared")) {
    visible = true;
    if (plan.fade) animation = SceneLayout.fade(root);
  }
}).observe(document.body, {
  attributes: true,
  attributeFilter: ["data-prepared"],
});
window.addEventListener("resize", () => {
  if (!settled) return;
  animation?.finish();
  const resume = wantsPlay;
  pause();
  layout();
  if (resume && !retired && !root.hidden) play();
});
window.addEventListener(
  "pagehide",
  () => {
    animation?.cancel();
    detach();
  },
  { once: true },
);
