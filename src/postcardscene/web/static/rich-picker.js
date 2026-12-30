// Navigation and explicit photo membership in the selected folder.
export function showFolder(data, folder, pick, widget, notify, changed) {
  const $ = (id) => document.getElementById(id);
  const nodes = data.names.map((name) => {
    const label = document.createElement("label"),
      check = document.createElement("input");
    check.type = "checkbox";
    check.checked = widget().picks?.includes(name) || false;
    check.onchange = () => {
      const picks = new Set(widget().picks || []);
      if (check.checked) picks.add(name);
      else picks.delete(name);
      if (!picks.size) {
        check.checked = true;
        return notify("Keep one pick or explicitly use the whole folder.");
      }
      widget().picks = [...picks];
      $("chosen").textContent = picks.size + " selected";
      changed();
    };
    label.append(check, " " + name);
    return label;
  });
  const nav = document.createElement("nav");
  nav.setAttribute("aria-label", "Source folders");
  const location = document.createElement("p");
  location.tabIndex = -1;
  location.textContent = folder || "Source folder";
  function link(label, path) {
    const b = document.createElement("button");
    b.className = "btn btn-theme d-block mb-1";
    b.textContent = label;
    b.onclick = () => pick(path);
    nav.append(b);
  }
  if (folder) link("Up", folder.split("/").slice(0, -1).join("/") || null);
  for (const name of data.folders || [])
    link("Open " + name, folder ? folder + "/" + name : name);
  $("picks").replaceChildren(
    location,
    nav,
    ...nodes,
    data.partial ? "Partial results" : nodes.length ? "" : "No photos found",
  );
  location.focus();
}
