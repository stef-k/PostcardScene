import { browserRequests, observeSamples } from "./immich-browse.js";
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
  if (old?.values.prefix)
    typed.value =
      (old.values.absolute ? "/" : "") + old.values.prefix.join("/");
  const picks = structuredClone(old?.values.picks || []);
  let album = "",
    view = "albums",
    session = "",
    generation = 0;
  function select(mode, values) {
    const immich = {
      version: 1,
      instance: key.slice(0, 64),
      kind,
      mode,
      values,
    };
    const config = JSON.stringify({ ...widget.configuration, immich });
    if (new TextEncoder().encode(config).length > 16384) {
      message.textContent =
        "Selection too large to save. Remove some items or choose an album or folder.";
      message.scrollIntoView();
      return;
    }
    apply(immich);
    dialog.close();
  }
  let albumName = "";
  const selection = renderPicks(el("immichPicks"), list, picks, old, () =>
    select("individual", { picks }),
  );
  const request = browserRequests(editor, key);
  let thumbnails;
  function stop() {
    generation++;
    thumbnails?.pause();
    dialog.querySelector("[data-retry]")?.remove();
  }
  function clearPage() {
    thumbnails?.disconnect();
    thumbnails = null;
    list.replaceChildren();
  }
  dialog.onclose = () => {
    stop();
    clearPage();
    list.inert = false;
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
    clearPage();
    session = reply.session;
    if (reply.albumName) albumName = reply.albumName;
    for (const row of reply.items) {
      const pick = picks.find(
        (p) => p.asset === row.id && p.album === (album || null),
      );
      if (pick && row.available && row.kind === kind)
        pick.label = caption(row.name);
    }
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
    thumbnails = observeSamples(list, session, request, dialog);
    if (reply.back) list.append(action("Back", () => load("back")));
    if (reply.more) list.append(action("Continue", () => load("next")));
    const heading = line(
      (albumName || (view === "albums" ? "Albums" : "Library")) +
        " · Page " +
        reply.page,
    );
    heading.tabIndex = -1;
    list.prepend(heading);
    heading.focus();
    if (reply.limited)
      list.append(
        line("Page limit reached. Restart or choose a narrower scope."),
      );
  }
  async function load(direction) {
    stop();
    const id = generation;
    const current = () => generation === id && dialog.open;
    const first = direction === "start";
    if (first) clearPage();
    list.inert = true;
    message.textContent = "Checking access…";
    let reply;
    try {
      reply = await request({ view, album, session, direction }, current);
    } catch {
      reply = {
        retry: !first,
        message: "Connection interrupted. Check your connection.",
      };
    }
    if (!current()) return;
    list.inert = false;
    if (reply.items) {
      render(reply);
      return;
    }
    const busy = reply.error === "busy";
    const resume = busy || reply.retry || (!first && reply.error === "offline");
    const expired = reply.error === "expired" && !first;
    const scope = albumName || (view === "albums" ? "Albums" : "Library");
    const retry = action(resume ? "Retry" : "Restart browsing", () => {
      if (!resume || first) return load("start");
      load(direction.startsWith("retry-") ? direction : "retry-" + direction);
    });
    let feedback = reply.message || "Unable to browse.";
    if (resume) {
      thumbnails?.resume();
      if (busy) feedback = "Browser busy. Retry to continue from this page.";
    } else {
      clearPage();
      if (expired)
        feedback =
          "This browsing session expired or ended. Restart " +
          scope +
          " from page one to check access again.";
      else {
        if (reply.error === "expired") feedback = "The request timed out.";
        feedback += " Restart " + scope + " to retry.";
      }
    }
    message.textContent = feedback + " Your selections are kept in this picker.";
    retry.dataset.retry = "";
    message.after(retry);
    retry.focus();
    message.scrollIntoView({ block: "nearest" });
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
  if (old?.mode === "album")
    open("assets", old.values.album, old.values.label || "Selected album");
  else if (old && old.mode !== "album")
    open(
      "assets",
      picks[0]?.album || "",
      picks[0]?.album ? "Selected album" : "",
    );
  else open("albums");
}
