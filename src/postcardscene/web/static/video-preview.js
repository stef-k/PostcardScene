const workspace = document.getElementById("workspace");
const messages = {
  retired: "Video preview unavailable. Choose a supported video preview memory budget in Settings → Advanced.",
  busy: "Preview busy, try again later.",
  memory: "Insufficient memory for preview. Check the preview budget in Settings.",
  timeout: "Preview timed out. Try again later.",
  storage: "Storage unavailable. Retry after it recovers.",
  unsupported: "No supported MP4 or WebM found.",
  absent: "No video found in this folder.",
  limit: "Search or sample limit reached. Try a narrower folder.",
  changed: "Selection or budget changed. Reload this draft before retrying.",
  disabled: "Video export is disabled on this host.",
  runtime: "Preview reader unavailable. Try again later.",
  invalid: "Check your session and reload the draft.",
};
let active;

export function previewActive() {
  return Boolean(active);
}

function label(attempt, text) {
  attempt.button.textContent = text;
  attempt.button.setAttribute("aria-label", text + " in " + attempt.row.path);
}

function status(attempt, text) {
  attempt.button.parentElement.querySelector("[role=status]").textContent = text;
}

export function stopVideo(text = "Preview stopped.") {
  const a = active;
  if (!a) return;
  active = null;
  a.controller.abort();
  clearTimeout(a.timer);
  clearTimeout(a.progress);
  if (a.video) {
    if (a.frame) a.video.cancelVideoFrameCallback(a.frame);
    a.video.pause();
    a.video.removeAttribute("src");
    a.video.load();
    a.video.remove();
  }
  if (a.url) URL.revokeObjectURL(a.url);
  label(a, "Preview one video muted");
  status(a, text);
}

function play(a, blob, partial) {
  const video = a.video = document.createElement("video");
  const failure = partial ? "The bounded sample could not play in this browser." :
    "This browser could not play the complete file.";
  const finish = text => { if (active === a) stopVideo(text); };
  if (!video.requestVideoFrameCallback) return finish(failure);
  video.defaultMuted = video.muted = video.playsInline = true;
  video.disableRemotePlayback = video.disablePictureInPicture = true;
  video.volume = 0;
  video.className = "d-block w-100 mt-2";
  video.height = 200;
  video.onvolumechange = () => { if (!video.muted || video.volume) finish("Preview stopped."); };
  video.onerror = () => finish(failure);
  let last = -1;
  let frames = 0;
  let first;
  const complete = () => finish(frames > 1 ? "Preview finished." : failure);
  video.onended = complete;
  function frame(now, data) {
    if (active !== a) return;
    if (video.videoWidth && video.videoHeight && data.mediaTime > last) {
      if (!frames++) {
        first = now;
        clearTimeout(a.timer);
        a.timer = setTimeout(complete, Math.min(2000, a.start + 10000 - now));
      } else if (frames === 2) status(a, "Playing muted.");
      last = data.mediaTime;
      clearTimeout(a.progress);
      a.progress = setTimeout(() => finish(failure), 1000);
      if (last >= 2 || now - first >= 2000) return complete();
    }
    a.frame = video.requestVideoFrameCallback(frame);
  }
  a.button.parentElement.append(video);
  video.src = a.url = URL.createObjectURL(blob);
  a.frame = video.requestVideoFrameCallback(frame);
  video.play().catch(() => finish(failure));
}

async function sample(a, revision) {
  const policy = a.policy;
  const response = await fetch(workspace.dataset.videoUrl, {
    method: "POST", redirect: "error", signal: a.controller.signal,
    body: new URLSearchParams({draft: workspace.dataset.draft, revision,
      index: a.row.index, csrf_token: workspace.dataset.csrf}),
  });
  if (active !== a) return;
  if (!response.ok) {
    const {error} = await response.json();
    if (active === a) stopVideo(messages[error] || messages.runtime);
    return;
  }
  const header = key => response.headers.get(key);
  if (header("X-Preview-Policy") !== policy.identity) return stopVideo(messages.changed);
  const format = header("X-Preview-Format");
  const size = Number(header("X-Preview-Size"));
  const expected = Math.min(size, policy.head + (format === "mp4" ? policy.tail : 0));
  if (!["mp4","webm"].includes(format) || !Number.isSafeInteger(size) ||
      size < 1 || size > policy.ceiling || header("Content-Type") !== "application/octet-stream" ||
      Number(header("Content-Length")) !== expected) return stopVideo(messages.runtime);
  const reader = response.body.getReader();
  const parts = [];
  let length = 0;
  while (active === a) {
    const {value, done} = await reader.read();
    if (done) break;
    length += value.length;
    if (length > expected) return stopVideo(messages.runtime);
    parts.push(value);
  }
  if (active !== a) return;
  if (length !== expected) return stopVideo(messages.runtime);
  const type = "video/" + format;
  let blob = new Blob(parts, {type});
  if (format === "mp4" && length < size) {
    const zero = new Blob([new Uint8Array(1 << 20)]);
    const gap = size - length;
    blob = new Blob([blob.slice(0, policy.head), ...Array(Math.floor(gap / zero.size)).fill(zero),
      zero.slice(0, gap % zero.size), blob.slice(policy.head)], {type});
  }
  play(a, blob, length < size);
}

export function readyVideo(revision, pending, failed) {
  const a = active;
  if (!a || a.sent) return;
  const group = document.getElementById("group-" + a.row.index);
  const button = group?.querySelector("[data-video]");
  if (!button || failed ||
      ["path","kind","recursive"].some(key => a.row[key] !== group.dataset[key])) {
    return stopVideo(messages.changed);
  }
  if (button !== a.button) {
    a.button = button;
    if (JSON.parse(button.dataset.policy).identity !== a.policy.identity) return stopVideo(messages.changed);
    label(a, "Stop");
  }
  if (pending) return;
  a.sent = true;
  status(a, "Loading muted preview…");
  sample(a, revision).catch(() => { if (active === a) stopVideo(messages.runtime); });
}

export function toggleVideo(button) {
  const previous = active?.button;
  stopVideo();
  if (button === previous) return;
  active = {button, policy: JSON.parse(button.dataset.policy), row: {...button.closest("article").dataset},
    controller: new AbortController(), start: performance.now()};
  label(active, "Stop");
  status(active, "Waiting for draft…");
  active.timer = setTimeout(() => stopVideo(messages.timeout), 8000);
}

window.addEventListener("pagehide", () => stopVideo());
document.addEventListener("visibilitychange", () => { if (document.hidden) stopVideo(); });
document.addEventListener("input", () => stopVideo());
document.addEventListener("submit", () => stopVideo());
document.addEventListener("click", event => {
  if (event.target.closest("button:not([data-video]), a")) stopVideo();
}, true);
