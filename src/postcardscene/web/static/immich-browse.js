// Navigation and lazy samples share one runtime Test slot. Finish or cancel
// even a late start before sending the next operation.
export function browserRequests(editor, key) {
  async function send(op, extra) {
    const response = await fetch(editor.dataset.weather, {
      method: "POST",
      redirect: "error",
      keepalive: op === "cancel",
      body: new URLSearchParams({
        csrf_token: editor.dataset.csrf,
        op,
        instance: key.slice(0, 64),
        revision: key.slice(64),
        ...extra,
      }),
      signal: AbortSignal.timeout(3000),
    });
    return response.json();
  }

  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  let tail = Promise.resolve();
  async function run(fields, current) {
    let reply;
    for (const delay of [0, 100, 250, 500]) {
      if (delay) await wait(delay);
      if (!current()) return;
      reply = await send("browse", fields);
      if (reply.error !== "busy" || fields.direction === "thumbnail") break;
    }
    const handle = reply.handle;
    if (!handle) return reply;
    let done = false;
    try {
      while (current()) {
        await wait(fields.direction === "thumbnail" ? 200 : 500);
        if (!current()) break;
        reply = await send("poll", { handle });
        if (reply.reason !== "testing") {
          done = true;
          return reply;
        }
      }
    } finally {
      if (!done) await send("cancel", { handle }).catch(() => {});
    }
  }
  return (fields, current) => {
    const result = tail.then(() => run(fields, current));
    tail = result.catch(() => {});
    return result;
  };
}

export function observeSamples(list, session, request, dialog) {
  const pending = new Set(),
    loaded = [];
  let running = false,
    paused = false;
  const current = () => dialog.open && !paused;

  async function load() {
    if (running || !current()) return;
    running = true;
    try {
      for (const img of pending) {
        pending.delete(img);
        if (!current() || !img.isConnected) break;
        const started = performance.now();
        const reply = await request(
          {
            direction: "thumbnail",
            album: img.dataset.handle,
            session,
            view: "assets",
          },
          current,
        );
        if (!current()) break;
        if (!reply.photo) {
          img.alt = "No sample";
          continue;
        }
        const remaining =
          1000 * reply.remaining - (performance.now() - started);
        if (remaining <= 0) continue;
        if (loaded.length >= 8) loaded.shift().removeAttribute("src");
        img.src = "data:image/jpeg;base64," + reply.photo;
        loaded.push(img);
        setTimeout(() => img.removeAttribute("src"), remaining);
      }
    } catch {
      /* Missing samples do not alter selection. */
    } finally {
      running = false;
    }
  }
  const observer = new IntersectionObserver((entries) => {
    for (const { target, isIntersecting } of entries) {
      if (isIntersecting) {
        pending.add(target);
        observer.unobserve(target);
      }
    }
    load();
  });
  for (const img of list.querySelectorAll("img")) observer.observe(img);
  return {
    pause() {
      paused = true;
    },
    resume() {
      paused = false;
      load();
    },
    disconnect() {
      paused = true;
      observer.disconnect();
      pending.clear();
      for (const img of loaded) img.removeAttribute("src");
    },
  };
}
