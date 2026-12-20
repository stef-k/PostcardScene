// One player per folder. Retire both the pending selection and the native
// media pipeline before reusing the element or removing the listing.
export function videoPreview(panel, folder, csrf) {
  const video = panel.querySelector("video");
  const stop = panel.querySelector("[data-stop]");
  const status = panel.querySelector("[role=status]");
  const form = panel.querySelector("form");
  let current;

  function retire(message = "", focus = current?.trigger) {
    if (!current) return;
    const restore = video.parentElement.contains(document.activeElement);
    const {controller} = current;
    current = null;
    controller.abort();
    video.pause();
    video.removeAttribute("src");
    video.load();
    video.parentElement.hidden = true;
    status.textContent = message;
    if (restore) focus.focus();
  }

  function failure(message) {
    retire(message, status);
  }

  function outsideViewport() {
    return video.getBoundingClientRect().top < 0 ||
      stop.getBoundingClientRect().bottom > window.innerHeight;
  }

  async function play(name, trigger) {
    retire();
    const controller = new AbortController();
    const {signal} = controller;
    current = {controller, trigger};
    status.textContent = "Opening " + name + "…";
    video.parentElement.hidden = false;
    video.setAttribute("aria-label", name);
    video.muted = true;
    stop.focus();
    video.scrollIntoView({block: "center", behavior: "instant"});
    // Check after responsive layout changes without pulling the user back.
    let layoutChanged = false;
    function checkLayout() {
      layoutChanged = true;
      requestAnimationFrame(() => {
        if (!signal.aborted && !video.paused && !document.fullscreenElement && outsideViewport()) {
          video.pause();
        }
      });
    }
    window.addEventListener("resize", checkLayout, {signal});
    document.addEventListener("fullscreenchange", () => {
      if (!document.fullscreenElement) checkLayout();
    }, {signal});
    try {
      const response = await fetch(panel.dataset.videoPreview, {
        method: "POST",
        body: new URLSearchParams({...folder, name, csrf_token: csrf}),
        signal: AbortSignal.any([signal, AbortSignal.timeout(12000)]),
      });
      if (signal.aborted) return;
      if (!response.ok) {
        if ([401, 403].includes(response.status)) return failure("Sign in again to play videos.");
        if (response.status === 400) return failure("Check the video name, extension and session.");
        if (response.status === 409) {
          const detail = await response.json().catch(() => null);
          if (signal.aborted) return;
          if (detail?.error === "network_reserved") {
            return failure("This folder is reserved for Network. Choose Network (NAS), reopen the folder and select the video again.");
          }
        }
        return failure("Video unavailable. Check the file, storage and mount, then try again.");
      }
      const {url} = await response.json();
      if (signal.aborted) return;
      video.addEventListener("error", () => {
        failure("Playback failed. This browser may not support the format, or the file or storage changed. Reopen the folder and try again.");
      }, {signal});
      video.addEventListener("playing", () => { status.textContent = name; }, {signal});
      video.addEventListener("waiting", () => { status.textContent = "Buffering " + name + "…"; }, {signal});
      video.addEventListener("ended", () => { status.textContent = name + " ended. Use Play to replay."; }, {signal});
      video.src = url;
      if (document.activeElement === stop) video.focus({preventScroll: true});
      if (layoutChanged && outsideViewport()) {
        status.textContent = "Use Play in the video controls.";
        return;
      }
      await video.play();
    } catch (error) {
      if (signal.aborted || error.name === "AbortError") return;
      if (error.name === "NotAllowedError") status.textContent = "Use Play in the video controls.";
      else failure("Cannot play this video. Check browser format support, storage and your connection.");
    }
  }

  stop.onclick = () => retire("Video stopped.");
  form.onsubmit = event => {
    event.preventDefault();
    play(form.querySelector("input").value, event.submitter || form.querySelector("button"));
  };
  panel.addEventListener("click", event => {
    if (event.target.dataset.video) play(event.target.dataset.video, event.target);
  });
  return retire;
}
