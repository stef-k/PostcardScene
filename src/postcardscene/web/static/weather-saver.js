import { preview } from "./saver-preview.js";
const $ = (id) => document.getElementById(id);
const form = $("saver-form"),
  ack = form.elements.confirm,
  add = $("add"),
  status = $("saver-status");
const settings = JSON.parse(form.dataset.settings),
  { rows, choices, revision } = settings;
const picker = Utility.labels(choices);
const title = (s) =>
  s === "feed"
    ? "Headlines"
    : s === "mapped"
      ? "Mapped value"
      : s[0].toUpperCase() + s.slice(1);
let dirty = false,
  blocked = false;
function item(tag, text, cls = "") {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = text;
  return el;
}
async function post(op, fields, signal) {
  const request = {
    method: "POST",
    body: new URLSearchParams({
      op,
      revision,
      csrf_token: form.elements.csrf_token.value,
      ...fields,
    }),
    // Distinguish a login redirect from a single failed cache request.
    redirect: op === "sample" ? "manual" : "error",
    signal,
  };
  let response;
  try {
    response = await fetch(form.action, request);
    if (op === "sample" && response.type === "opaqueredirect")
      return { error: "expired" };
    // Headers can succeed even when the sample stream ends prematurely.
    return await response.json();
  } catch (error) {
    if (op !== "sample" || signal.aborted || (response && !response.ok))
      throw error;
    return { message: "Local cache check failed" };
  }
}
function error(text) {
  status.setAttribute("role", "alert");
  status.textContent = text;
  status.className = "alert alert-warning";
  status.focus();
}
function block(text) {
  blocked = true;
  $("save-saver").disabled = true;
  $("reload").hidden = false;
  error(text);
}
const invalidate = preview(rows, settings, post, block);
const weather = () => rows.filter((r) => r.kind === "weather");
const taken = (b) => rows.some((r) => r.binding === b);
const summary = rows.map((r, i) =>
  r.kind === "weather"
    ? "Weather · " +
      (Utility.labels(rows)[i] || r.name) +
      " °" +
      (r.options?.units || "?")
    : [
        title(r.kind),
        options(r.kind).find(
          (s) =>
            s.binding === r.binding && s.options.mapping === r.options?.mapping,
        )?.name || r.name,
      ]
        .filter(Boolean)
        .join(" · "),
);
$("saved-summary").textContent =
  "Saved · " +
  (summary.join(" → ") || "No components · built-in Clock and Date");
function edit() {
  dirty = true;
  ack.checked = false;
  if (!blocked) {
    status.removeAttribute("role");
    status.textContent = "";
    status.className = "";
  }
  invalidate();
}
function change(index, message) {
  render();
  edit();
  const row = $("rows").children[Math.min(index, rows.length - 1)];
  (row?.querySelector("select") || row || add).focus();
  $("changes").textContent = message;
}
function action(text, disabled, onClick) {
  const button = item("button", text, "btn btn-outline-secondary");
  button.type = "button";
  button.disabled = disabled;
  button.onclick = onClick;
  return button;
}
function weatherFields(box, row, i, name) {
  const label = item("label", "Source", "d-block");
  const select = item("select", "", "form-select");
  select.required = true;
  select.add(new Option("Choose a Weather Source", ""));
  choices.forEach((c, j) => {
    const option = new Option(c.name + " · " + picker[j], c.binding);
    option.disabled = taken(c.binding) && c.binding !== row.binding;
    select.add(option);
  });
  select.value = row.binding;
  select.onchange = () => {
    const source = choices.find((c) => c.binding === select.value);
    rows[i] = {
      kind: "weather",
      binding: "",
      options: row.options || { ...WeatherCard.defaults },
      ...source,
    };
    change(i, "Weather Source changed.");
  };
  label.append(select);
  box.append(label);
  if (row.error)
    box.append(
      item(
        "p",
        row.name +
          " · Unavailable (" +
          row.error +
          "). Remove or replace this row, save, then repair in Sources.",
        "text-warning-emphasis",
      ),
    );
  if (name) box.append(item("bdi", name, "d-block my-2"));
  if (!row.options) return;
  const units = item("label", "Units", "d-block my-2"),
    scale = item("select", "", "form-select");
  for (const u of ["C", "F"]) scale.add(new Option("°" + u, u));
  scale.value = row.options.units;
  scale.onchange = () => {
    row.options.units = scale.value;
    edit();
  };
  units.append(scale);
  box.append(units);
  const switches = item("div", "", "d-flex flex-wrap gap-2");
  for (const k of ["place", "icon", "today", "humidity"]) {
    const check = item("input", "", "form-check-input me-2");
    check.type = "checkbox";
    check.checked = row.options[k];
    check.disabled = k === "place" && weather().length > 1;
    check.onchange = () => {
      row.options[k] = check.checked;
      edit();
    };
    const line = item("label", title(k), "py-2");
    line.prepend(check);
    switches.append(line);
  }
  box.append(switches);
  if (weather().length > 1)
    box.append(
      item(
        "p",
        "Multiple Weather rows always show location labels, even with Place off.",
      ),
    );
  if (row.binding) {
    const note = item("p", "Preview to check availability.", "mb-0");
    note.id = "observation-" + i;
    box.append(note);
  }
}
function options(kind) {
  return (settings.panels || [])
    .filter((s) => s.panel === (kind === "feed" ? "headlines" : "mapped_value"))
    .flatMap((s) =>
      (kind === "feed" ? [{}] : s.fields).map((f) => ({
        name: s.name + (f.label ? " · " + f.label : ""),
        binding: s.key,
        options: f.id ? { mapping: f.id } : {},
      })),
    );
}
function panelFields(box, row, i) {
  const label = item("label", "Source and field", "d-block");
  const select = item("select", "", "form-select");
  select.required = true;
  select.add(new Option("Choose a saved Source", ""));
  const items = options(row.kind);
  items.forEach((s, j) => {
    const o = new Option(s.name, String(j));
    const matches = (r) =>
      r.binding === s.binding && r.options?.mapping === s.options.mapping;
    o.disabled = rows.some((r) => r !== row && matches(r));
    select.add(o);
    o.selected = matches(row);
  });
  select.onchange = () => {
    rows[i] = { kind: row.kind, ...items[select.value] };
    change(i, "Selection changed");
  };
  const note = item(
    "p",
    row.error
      ? "Repair or remove this Source."
      : "Preview to check availability.",
  );
  note.id = "observation-" + i;
  label.append(select);
  box.append(label, note);
}
function render() {
  const names = Utility.labels(rows);
  $("components").textContent = "Components · " + rows.length + " of 4";
  $("rows").replaceChildren();
  rows.forEach((r, i) => {
    const box = item("fieldset", "", "border rounded p-2 mb-3");
    box.tabIndex = -1;
    box.append(
      item("legend", i + 1 + ". " + title(r.kind), "fs-6 fw-semibold"),
    );
    const controls = item("div", "", "d-flex flex-wrap gap-2 mb-2");
    function move(to) {
      rows.splice(to, 0, ...rows.splice(i, 1));
      change(to, "Moved to position " + (to + 1));
    }
    controls.append(
      action("Up", !i, () => move(i - 1)),
      action("Down", i === rows.length - 1, () => move(i + 1)),
      action("Remove", false, () => {
        rows.splice(i, 1);
        change(i, "Component removed.");
      }),
    );
    box.append(controls);
    if (["feed", "mapped"].includes(r.kind)) panelFields(box, r, i);
    if (r.kind === "weather") weatherFields(box, r, i, names[i]);
    $("rows").append(box);
  });
  add.value = "";
  for (const option of add.options) {
    option.disabled = ["feed", "mapped"].includes(option.value)
      ? rows.filter((r) => r.kind === option.value && !r.error).length >=
        options(option.value).length
      : option.value === "weather"
        ? weather().filter((r) => !r.error).length >= choices.length
        : rows.some((r) => r.kind === option.value);
  }
  add.disabled =
    rows.length === 4 || [...add.options].slice(1).every((o) => o.disabled);
  $("capacity").textContent = [
    !rows.length && "The built-in Clock and Date will appear.",
    rows.length === 4 && "Full. Remove a row to add another.",
    "Use Clock, Date, each Weather Source, feed or mapped field once.",
    !choices.length &&
      "No eligible Weather Sources. Add or repair one in Sources.",
  ]
    .filter(Boolean)
    .join(" ");
}
add.onchange = () => {
  const kind = add.value;
  if (!kind) return;
  rows.push(
    kind === "weather"
      ? { kind, binding: "", options: { ...WeatherCard.defaults } }
      : { kind },
  );
  change(rows.length - 1, title(kind) + " added.");
};
function reload() {
  dirty = false;
  location.hash = "saver";
  location.reload();
}
$("reload").onclick = $("cancel-saver").onclick = reload;
window.addEventListener("beforeunload", (e) => {
  if (dirty) {
    e.preventDefault();
    e.returnValue = true;
  }
});
form.onsubmit = async (e) => {
  e.preventDefault();
  if (blocked || !ack.checked) return;
  const data = rows.map(({ kind, options, binding }) => ({
    kind,
    options,
    binding,
  }));
  const controls = [...form.querySelectorAll("button,select,input")].filter(
    (el) => !el.disabled,
  );
  controls.forEach((el) => (el.disabled = true));
  ack.checked = false;
  try {
    const reply = await post(
      "saver",
      { rows: JSON.stringify(data), confirm: "yes" },
      AbortSignal.timeout(8000),
    );
    if (reply.location) {
      reload();
      return;
    }
    controls.forEach((el) => (el.disabled = false));
    if (reply.error === "conflict")
      block("Settings or a Source changed. Compare your draft, then reload.");
    else error(reply.message || "Check each Source and try again.");
  } catch {
    controls.forEach((el) => (el.disabled = false));
    block("Save uncertain · reload to verify.");
  }
};
ack.checked = false;
render();
if (status.textContent) {
  // Wait for the reload to restore its scroll position and fragment.
  window.addEventListener("pageshow", () => {
    requestAnimationFrame(() => {
      status.focus({ preventScroll: true });
      status.scrollIntoView({ block: "center", behavior: "instant" });
    });
  });
}
