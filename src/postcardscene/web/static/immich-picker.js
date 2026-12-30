const el = (id) => document.getElementById(id);
function action(label, run) {
  const b = document.createElement("button");
  b.className = "btn btn-theme";
  b.textContent = label;
  b.type = "button";
  b.onclick = run;
  return b;
}
function line(text) {
  const p = document.createElement("p");
  p.textContent = text;
  return p;
}
export function chooseImmich(widget, apply) {
  const dialog = el("immichPicker");
  const list = el("immichItems");
  const message = el("immichMessage");
  const editor = el("editor");
  const kind = widget.kind === "video" ? "VIDEO" : "IMAGE";
  const key = widget.source;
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
  function selected() {
    const target = el("immichPicks");
    target.replaceChildren(line(picks.length + " selected"));
    picks.forEach((pick, i) => {
      const row = line(i + 1 + " · " + pick.asset.slice(0, 8));
      if (i)
        row.append(
          action("Move earlier", () => {
            picks.splice(i - 1, 0, ...picks.splice(i, 1));
            selected();
          }),
        );
      row.append(
        action("Remove", () => {
          picks.splice(i, 1);
          selected();
        }),
      );
      target.append(row);
    });
    if (picks.length)
      target.append(
        action("Use selected items", () => select("individual", { picks })),
      );
  }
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
  function stop() {
    generation++;
    if (handle) send("cancel", { handle }).catch(() => {});
    handle = null;
  }
  dialog.onclose = () => {
    stop();
    list.replaceChildren();
  };
  function folder(row) {
    const [library, absolute, components] = row.directory;
    const prefix = document.createElement("select");
    const label = document.createElement("label");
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
    prefix.value = components.length;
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
    const prompt = document.createElement("label");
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
  function assetRow(row) {
    const item = line(
      row.name + " · " + row.kind + " · " + row.width + " × " + row.height,
    );
    if (!row.available || row.kind !== kind)
      item.append(" · Unavailable or incompatible type");
    else
      item.append(
        action("Add", () => {
          if (picks.some((p) => p.asset === row.id)) return;
          if (picks.length >= 768) {
            message.textContent = "Choose at most 768 items.";
            return;
          }
          picks.push({ asset: row.id, album: album || null });
          selected();
        }),
      );
    if (row.directory) item.append(action("Choose folder", () => folder(row)));
    else if (!album) item.append(" · No suitable path. Try an album.");
    return item;
  }
  function render(reply) {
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
    if (album)
      list.append(action("Use whole album", () => select("album", { album })));
    for (const row of reply.items) {
      list.append(
        view === "albums"
          ? action(row.name + (row.shared ? " · Shared" : ""), () =>
              open("assets", row.id),
            )
          : assetRow(row),
      );
    }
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
  function open(type, id = "") {
    view = type;
    album = id;
    load("start");
  }
  el("immichAlbums").onclick = () => open("albums");
  el("immichLibrary").onclick = () => open("assets");
  el("immichCancel").onclick = () => dialog.close();
  selected();
  dialog.showModal();
  open("albums");
}
