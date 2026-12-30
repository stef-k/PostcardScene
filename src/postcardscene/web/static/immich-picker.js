import { action, caption, renderPicks } from "./immich-selection.js";
const el = (id) => document.getElementById(id);
function line(text) {
  const p = document.createElement("p");
  p.textContent = text;
  return p;
}
function matchFolder(rows, typed) {
  for (const row of rows) {
    if (!row.directory) continue;
    const [, absolute, components] = row.directory;
    const prefix =
      typed === "/" || typed === "" ? [] : typed.replace(/^\//, "").split("/");
    if (
      typed.startsWith("/") === absolute &&
      prefix.every((part, i) => part === components[i])
    )
      return [row, prefix.length];
  }
}

function findFolder(rows, list, message, select, input) {
  const label = document.createElement("label");
  label.className = "d-block";
  label.textContent = "Server folder prefix";
  label.append(input);
  list.append(
    label,
    action("Find on page", () => {
      const match = matchFolder(rows, input.value);
      if (!match) {
        message.textContent =
          "No matching folder on this page. Continue to search later pages or choose a listed example.";
        input.focus();
        return;
      }
      folder(match[0], list, message, select, match[1]);
    }),
  );
}

function folder(row, list, message, select, depth) {
  const [library, absolute, components] = row.directory;
  const prefix = document.createElement("select");
  prefix.className = "form-select w-100";
  const label = document.createElement("label");
  label.className = "d-block w-100";
  label.textContent = "Server folder";
  label.append(prefix);
  for (let i = 0; i <= components.length; i++) {
    prefix.add(
      new Option(
        (absolute ? "/" : "") + components.slice(0, i).join("/") ||
          "Library root",
        i,
      ),
    );
  }
  prefix.value = depth ?? components.length;
  message.textContent =
    "Select an ancestor of this example. Other matches are checked during refresh.";
  const scope = () => ({
    library,
    absolute,
    prefix: components.slice(0, Number(prefix.value)),
  });
  list.replaceChildren(
    label,
    action("Direct files", () =>
      select("folder", { ...scope(), recursive: false }),
    ),
    action("Include subfolders", () =>
      select("folder", { ...scope(), recursive: true }),
    ),
  );
  const names = document.createElement("textarea");
  names.className = "form-control w-100";
  const prompt = document.createElement("label");
  prompt.className = "d-block w-100";
  prompt.textContent =
    "Named subfolders · one literal name per line, case sensitive";
  prompt.append(names);
  list.append(
    prompt,
    line(
      "Match any of these names below the chosen folder, including all their descendants.",
    ),
    action("Use named subfolders", () => {
      const values = [...new Set(names.value.split("\n"))];
      if (
        values.length > 16 ||
        values.some(
          (n) =>
            !n ||
            n === "." ||
            n === ".." ||
            /[\/\\\p{Cc}]/u.test(n) ||
            new TextEncoder().encode(n).length > 255,
        )
      ) {
        message.textContent =
          "Enter 1–16 directory names without slashes or empty lines.";
        names.focus();
        return;
      }
      select("named", { ...scope(), names: values });
    }),
  );
  prefix.focus();
}

export function chooseImmich(widget, apply) {
  const dialog = el("immichPicker");
  const list = el("immichItems");
  const message = el("immichMessage");
  const editor = el("editor");
  const kind = widget.kind === "video" ? "VIDEO" : "IMAGE";
  const key = widget.source;
  const typed = document.createElement("input");
  typed.className = "form-control";
  typed.autocomplete = "off";
  const old = widget.configuration.immich;
  const picks = structuredClone(old?.values.picks || []);
  let album = "",
    view = "albums",
    session = "",
    handle,
    generation = 0;
  function select(mode, values) {
    apply({ version: 1, instance: key.slice(0, 64), kind, mode, values });
    dialog.close();
  }
  let albumName = "";
  const selection = renderPicks(el("immichPicks"), list, picks, old, () =>
    select("individual", { picks }),
  );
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
  let thumbnails;
  function stop() {
    thumbnails?.disconnect();
    generation++;
    if (handle) send("cancel", { handle }).catch(() => {});
    handle = null;
  }
  dialog.onclose = () => {
    stop();
    list.replaceChildren();
  };
  function assetRow(row) {
    const item = line(
      row.name +
        " · " +
        row.kind +
        " · " +
        row.width +
        " × " +
        row.height +
        (row.date ? " · " + row.date : ""),
    );
    if (row.thumbnail) {
      const img = new Image();
      img.width = 80;
      img.alt = "Sample";
      img.dataset.handle = row.thumbnail;
      item.prepend(img);
    }
    if (!row.available || row.kind !== kind)
      item.append(" · Unavailable or incompatible type");
    else {
      const add = action("Add", () => {
        const index = picks.findIndex((p) => p.asset === row.id);
        if (index >= 0) {
          message.textContent =
            "Already selected at position " +
            (index + 1) +
            ". Each item can only be added once.";
          selection.locate(index);
          return;
        }
        if (picks.length >= 768) {
          message.textContent = "Choose at most 768 items.";
          return;
        }
        picks.push({
          asset: row.id,
          album: album || null,
          label: caption(row.name),
        });
        selection.update();
        message.textContent =
          "Added " + row.name + " · " + picks.length + " selected";
      });
      add.dataset.asset = row.id;
      item.append(add);
    }
    if (row.directory)
      item.append(
        action("Choose folder", () => folder(row, list, message, select)),
      );
    else if (!album) item.append(" · No suitable path. Try an album.");
    return item;
  }
  function render(reply) {
    const id = generation;
    session = reply.session;
    list.replaceChildren();
    message.textContent = reply.items.length
      ? "Choose media"
      : reply.more
        ? "No owned items on this page."
        : album
          ? "Empty album"
          : view === "albums"
            ? "No visible albums"
            : "No visible library items";
    if (view === "assets" && !album)
      findFolder(reply.items, list, message, select, typed);
    if (album) {
      const excluded = reply.items.filter(
        (r) => !r.available || r.kind !== kind,
      ).length;
      list.append(
        line(albumName),
        action("Use whole album", () =>
          select("album", { album, label: caption(albumName) }),
        ),
        line(
          excluded +
            " excluded on this page · only available " +
            (kind === "IMAGE" ? "photos" : "videos") +
            " will play.",
        ),
      );
    }
    for (const row of reply.items) {
      list.append(
        view === "albums"
          ? action(
              row.name +
                (row.shared ? " · Shared" : "") +
                (old?.values.album === row.id ? " · Selected" : ""),
              () => open("assets", row.id, row.name),
            )
          : assetRow(row),
      );
    }
    selection.update();
    thumbnails = observeSamples(
      list,
      session,
      send,
      () => dialog.open && generation === id,
    );
    if (reply.back) list.append(action("Back", () => load("back")));
    if (reply.more) list.append(action("Continue", () => load("next")));
    if (reply.limited)
      list.append(
        line("Page limit reached. Restart or choose a narrower scope."),
      );
  }
  async function load(direction) {
    stop();
    const id = generation;
    message.textContent = "Checking access…";
    list.replaceChildren();
    try {
      let reply = await send("browse", { view, album, session, direction });
      if (generation !== id) {
        if (reply.handle) await send("cancel", { handle: reply.handle });
        return;
      }
      handle = reply.handle;
      while (handle && generation === id) {
        await new Promise((resolve) => setTimeout(resolve, 500));
        if (generation !== id) return;
        reply = await send("poll", { handle });
        if (reply.reason !== "testing") break;
      }
      if (generation !== id) return;
      handle = null;
      if (reply.items) render(reply);
      else message.textContent = reply.message || "Unable to browse.";
    } catch {
      if (generation === id) message.textContent = "Connection unavailable.";
    }
    if (generation === id && !list.childElementCount)
      list.append(action("Retry", () => load("start")));
  }
  function open(type, id = "", name = "") {
    albumName = name;
    view = type;
    album = id;
    load("start");
  }
  el("immichAlbums").onclick = () => open("albums");
  el("immichLibrary").onclick = () => open("assets");
  el("immichCancel").onclick = () => dialog.close();
  dialog.showModal();
  if (old?.mode === "album" && old.values.label)
    open("assets", old.values.album, old.values.label);
  else if (old && old.mode !== "album")
    open(
      "assets",
      picks[0]?.album || "",
      picks[0]?.album ? "Selected album" : "",
    );
  else open("albums");
}

function observeSamples(list, session, send, current) {
  const pending = new Set(),
    loaded = [];
  let running = false;
  let active;
  async function load() {
    if (running) return;
    running = true;
    try {
      for (const img of pending) {
        pending.delete(img);
        if (!current() || !img.isConnected) break;
        const started = performance.now();
        let reply = await send("browse", {
          direction: "thumbnail",
          album: img.dataset.handle,
          session,
          view: "assets",
        });
        const handle = (active = reply.handle);
        while (handle && current()) {
          await new Promise((resolve) => setTimeout(resolve, 200));
          reply = await send("poll", { handle });
          if (reply.reason !== "testing") break;
        }
        if (!current()) {
          if (handle) await send("cancel", { handle });
          break;
        }
        active = null;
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
    disconnect() {
      observer.disconnect();
      pending.clear();
      if (active) send("cancel", { handle: active }).catch(() => {});
    },
  };
}
