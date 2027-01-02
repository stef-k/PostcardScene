export function panelOptions(w, state, weather, change, draw) {
  const $ = (id) => document.getElementById(id);
  const feed = w.kind === "headlines",
    box = $("panelOptions");
  $("feedLimit").hidden = !feed;
  box.hidden = !feed && w.kind !== "mapped_value";
  if (box.hidden) return;
  $("newSource").textContent = feed ? "Add news feed" : "Add mapped JSON";
  const label = document.createElement("label"),
    select = document.createElement("select");
  label.textContent = feed ? "Second feed (optional)" : "Mapped field";
  select.add(new Option(feed ? "None" : "Choose a field", ""));
  const key = feed ? "second" : "mapping";
  const rows = feed
    ? state.sources.filter((s) => s.panel === w.kind && s.key !== w.source)
    : state.sources.find((s) => s.key === w.source)?.fields || [];
  for (const row of rows)
    select.add(new Option(row.name || row.label, row.key || row.id));
  select.value = w.configuration[key] || "";
  if (!select.value && w.configuration[key])
    select.add(
      new Option("Changed · replace", w.configuration[key], true, true),
    );
  select.onchange = () => {
    w.configuration[key] = select.value || null;
    change();
  };
  label.append(select);
  box.replaceChildren(label);
  function button(title, click) {
    const b = document.createElement("button");
    b.className = "btn btn-theme";
    b.textContent = title;
    b.onclick = click;
    box.append(b);
  }
  if (feed) {
    if (w.configuration.second && w.source)
      button("Move up", () => {
        [w.source, w.configuration.second] = [w.configuration.second, w.source];
        change();
      });
    button("Next sample", () => {
      weather.next(w);
      draw();
    });
  }
}
