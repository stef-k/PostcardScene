export function pickName(pick, index) {
  return (
    index +
    1 +
    " · " +
    (pick.label || "Saved item · locate in library or album")
  );
}

export function selectionSummary(selection) {
  if (!selection) return "Choose media";
  const { mode, values } = selection;
  if (mode === "album")
    return "Whole album · " + (values.label || "See selected album in Albums");
  if (mode === "individual")
    return (
      values.picks.length +
      " selected · " +
      values.picks.map(pickName).join(" / ")
    );
  const path = (values.absolute ? "/" : "") + values.prefix.join("/");
  return (
    "Folder · " +
    (path || "Library root") +
    (mode === "named"
      ? " · Include descendants of named subfolders · " +
        values.names.map((n) => "“" + n + "”").join(" or ")
      : values.recursive
        ? " · Include subfolders"
        : " · Direct files only")
  );
}

export function caption(name) {
  const chars = Array.from(name);
  return chars.length > 255
    ? chars.slice(0, 254).join("") + "…"
    : name || "Untitled";
}

export function renderPicks(target, list, picks, old, apply) {
  const controls = [];
  const message = document.getElementById("immichMessage");
  function update(focus, moving = false) {
    controls.length = 0;
    const summary = document.createElement("p");
    summary.textContent =
      !picks.length && old && old.mode !== "individual"
        ? "Current selection · " + selectionSummary(old)
        : picks.length + " selected";
    target.replaceChildren(summary);
    picks.forEach((pick, i) => {
      const row = document.createElement("p");
      row.textContent = pickName(pick, i);
      const earlier = action("Move earlier", () => {
        picks.splice(i - 1, 0, ...picks.splice(i, 1));
        update(i - 1, true);
        message.textContent =
          "Moved to position " + i + " · " + (pick.label || "Saved item");
      });
      const remove = action("Remove", () => {
        picks.splice(i, 1);
        update(Math.min(i, picks.length - 1));
        message.textContent = "Removed " + (pick.label || "item " + (i + 1));
      });
      row.tabIndex = -1;
      if (i) row.append(earlier);
      row.append(remove);
      controls.push({ earlier, row });
      target.append(row);
    });
    if (picks.length) target.append(action("Use selected items", apply));
    for (const button of list.querySelectorAll("[data-asset]")) {
      const i = picks.findIndex((p) => p.asset === button.dataset.asset);
      button.textContent = i < 0 ? "Add" : "Selected · #" + (i + 1);
      button.setAttribute("aria-pressed", String(i >= 0));
    }
    if (focus === -1) document.getElementById("immichLibrary").focus();
    else if (focus !== undefined)
      controls[focus][moving && focus ? "earlier" : "row"].focus();
  }
  update();
  return { update, locate: (i) => controls[i].row.focus() };
}

export function action(label, run) {
  const b = document.createElement("button");
  b.className = "btn btn-theme";
  b.textContent = label;
  b.type = "button";
  b.onclick = run;
  return b;
}

export function availability(selection, { reason, missing }) {
  const { mode, values } = selection;
  if (reason === "no_matches") {
    if (mode === "named")
      return "No matches. Check the scope and exact, case-sensitive folder names. Only folders below the selected folder match.";
    if (mode === "folder")
      return "No matching media. Check the folder, media type and Include subfolders setting.";
    if (mode === "album")
      return "No matching media. Check the album contents and media type.";
    missing = "1".repeat(values.picks.length);
  }
  if (!missing) return "";
  const names = values.picks.map(pickName).filter((_, i) => missing[i] === "1");
  const count = values.picks.length;
  return (
    count -
    names.length +
    " of " +
    count +
    " available. Missing · " +
    names.join(" / ") +
    ". Restore access or edit the selection to remove or replace missing items."
  );
}
