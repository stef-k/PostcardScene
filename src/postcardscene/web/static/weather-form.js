export function weatherForm(form, run) {
  const f = form.elements,
    el = (id) => document.getElementById(id);
  const label = (p) =>
    [
      p.name,
      p.admin1,
      p.country_code,
      p.timezone,
      p.latitude,
      p.longitude,
      "ID " + p.id,
    ]
      .filter(Boolean)
      .join(" · ");
  let replace = !el("replace");
  const original = [f.primary.value, f.backup.value, f.choice.value].join();
  function update() {
    if (f.primary.value === f.backup.value) f.backup.value = "";
    for (const o of f.backup.options) o.disabled = o.value === f.primary.value;
    const providers = [f.primary, f.backup].filter((s) => s.value);
    const pirate = providers.some((s) => s.value === "pirate");
    el("pirate").hidden = !pirate;
    el("credential").hidden =
      !replace &&
      original === [f.primary.value, f.backup.value, f.choice.value].join();
    f.token.disabled = !pirate || el("credential").hidden;
    el("consent1-label").closest("div").hidden = !f.backup.value;
    f.member.replaceChildren(
      ...providers.map((s, i) => {
        const name = s.selectedOptions[0].text;
        f["consent" + i].value = s.value;
        el("consent" + i + "-label").textContent =
          "I accept the terms, privacy and free limits for " +
          name +
          " as " +
          s.name +
          " for this place, including Test and automatic refresh.";
        return new Option(name, s.value);
      }),
    );
    demand();
  }
  function demand() {
    el("demand").textContent =
      Number(form.dataset.demand) +
        (f.enabled.checked ? 60 / f.minutes.value : 0) >
      12
        ? "Configured demand including backups exceeds 12 calls/hour. Refresh may be delayed."
        : "";
  }
  function reset() {
    f.consent0.checked = f.consent1.checked = f.review.checked = false;
    f.token.value = "";
    update();
  }
  function clear() {
    el("places").replaceChildren();
    f.choice.value = "";
    el("changePlace").hidden = true;
    el("lookup").hidden = false;
    reset();
  }
  el("changePlace").onclick = () => {
    f.query.value = "";
    f.query.dispatchEvent(new Event("input", { bubbles: true }));
    f.query.focus();
  };
  if (el("replace"))
    el("replace").onclick = () => {
      replace = true;
      update();
      f.token.focus();
    };
  el("search").onclick = () => run("search");
  form.addEventListener("input", (e) => {
    if (e.target === f.query || e.target === f.permission) clear();
    if (e.target === f.choice || e.target === f.query)
      el("choice-error").textContent = "";
    if ([f.primary, f.backup].includes(e.target)) reset();
    if (e.target !== f.review) f.review.checked = false;
    el("sample").textContent = "";
    demand();
  });
  update();
  return (result) => {
    if (result.choices) {
      el("places").replaceChildren();
      for (const p of result.choices) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "btn btn-theme d-block text-break my-2";
        b.textContent = label(p);
        b.onclick = () => {
          f.choice.value = p.choice;
          f.choice.dispatchEvent(new Event("input", { bubbles: true }));
          reset();
          el("places").textContent = label(p);
          el("lookup").hidden = true;
          el("changePlace").hidden = false;
          el("sample").textContent = "Sample · " + p.name + " · 18°C · Clear";
          f.primary.focus();
        };
        el("places").append(b);
      }
      result.message = result.choices.length
        ? "Choose a place."
        : "No matches. Try a city and region or country.";
      if (!result.choices.length) el("places").textContent = result.message;
      el("places").focus();
    }
    const b = result.weather;
    if (b)
      result.message = [
        b.place,
        b.supplier === "pirate" ? "Pirate Weather" : "Open-Meteo",
        b.temperature + "°C",
        b.condition || "Conditions unknown",
        b.humidity == null ? "Humidity missing" : b.humidity + "%",
        b.zone_mismatch
          ? "Daily boundaries differ"
          : b.daily
            ? Object.entries(b.daily)
                .map(
                  ([date, d]) =>
                    date +
                    " · " +
                    (d.range ? d.range.join(" to ") + "°C" : "No high/low") +
                    " " +
                    (d.condition || ""),
                )
                .join("\n")
            : "No forecast",
      ].join(" · ");
  };
}
