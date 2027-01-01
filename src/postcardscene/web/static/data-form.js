// Format the inspected decimal without rounding it through a binary Number.
function amount(sample, field) {
  const m = /^(-?)(\d+)(?:\.(\d+))?(?:[eE]([+-]?\d+))?$/.exec(sample);
  if (!m) return null;
  const digits = (m[2] + (m[3] || "")).replace(/^0+/, "");
  const exponent = digits ? Number(m[4] || 0) - (m[3]?.length || 0) : 0;
  if (digits.length > 32 || Math.abs(exponent + digits.length - 1) > 32)
    return null;
  const places = field.decimals;
  const shift = exponent + places + (field.format === "fraction" ? 2 : 0);
  const d = 10n ** BigInt(Math.max(0, -shift));
  const n = BigInt(digits || 0) * 10n ** BigInt(Math.max(0, shift));
  let value = n / d;
  if ((n % d) * 2n > d || ((n % d) * 2n === d && value % 2n)) value++;
  let str = String(value).padStart(places + 1, "0");
  if (places) str = str.slice(0, -places) + "." + str.slice(-places);
  if (value) str = m[1] + str;
  if (field.format === "currency") return field.unit + " " + str;
  return field.format === "number"
    ? (str + " " + field.unit).trim()
    : str + "%";
}
function node(tag, text, cls = "") {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = text;
  el.dir = "auto";
  return el;
}
function button(label, click) {
  const el = node("button", label, "btn btn-outline-primary my-1 me-2");
  el.type = "button";
  el.onclick = click;
  return el;
}
const parts = (path) =>
  path
    .slice(1)
    .split("/")
    .map((k) => k.replaceAll("~1", "/").replaceAll("~0", "~"));
export function dataForm(form) {
  const $ = (id) => document.getElementById(id),
    f = form.elements,
    dataInspection = $("dataInspection");
  const label = f.definitions ? "Test and inspect" : "Test and preview";
  $("test").textContent = label;
  let rows = [],
    replace = null,
    previous = "";
  const fields = JSON.parse(f.definitions?.value || "[]");
  const original = structuredClone(fields);
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) location.reload();
  });
  f.origin.addEventListener("input", () => {
    try {
      const host = new URL(f.origin.value).hostname;
      for (const input of [f.name, f.credit])
        if (!input.value || input.value === previous) input.value = host;
      previous = host;
    } catch {}
  });
  f.credit.addEventListener("input", () => draw());
  function sync() {
    f.definitions.value = JSON.stringify(fields);
    $("confirmRepair").hidden = !fields.some(
      (field) =>
        field.id &&
        original.some(
          (o) =>
            o.id === field.id &&
            (field.path !== o.path || field.parents !== o.parents),
        ),
    );
  }
  function changed() {
    sync();
    f.definitions.dispatchEvent(new Event("input", { bubbles: true }));
  }
  function draw() {
    if (!f.definitions) return;
    $("definitions").replaceChildren();
    fields.forEach((field, i) => {
      const box = node("fieldset", "", "border rounded p-2 mb-2 text-break");
      const sample = rows.find(
        (r) => r.path === field.path && r.parents === field.parents,
      );
      box.append(
        node(
          "legend",
          parts(field.path).join(" › ") + " · " + field.type,
          "fs-6 fw-semibold",
        ),
      );
      const prior = original.find((r) => r.id === field.id);
      if (prior && (prior.path !== field.path || prior.parents !== field.parents))
        box.append(
          node(
            "p",
            "Replacing " + parts(prior.path).join(" › ") +
              ". Check the label and units before saving.",
          ),
        );
      const preview = node("p", "", "my-2 fw-semibold");
      function refresh() {
        let val;
        if (sample?.type === field.type) {
          val =
            field.format !== "text"
              ? sample.numeric || sample.type === "number"
                ? amount(sample.sample, field)
                : null
              : field.type === "boolean"
                ? sample.sample
                  ? "Yes"
                  : "No"
                : sample.sample;
        }
        preview.textContent =
          val && val.length <= (field.format === "text" ? 128 : 48)
            ? ["Preview from test", field.label, val, f.credit.value].join(
                " · ",
              )
            : rows.length
              ? "Missing or incompatible. Inspect again and replace the field."
              : "Inspect again for a preview.";
      }
      function input(key, title, choices) {
        const control = node(
          choices ? "select" : "input",
          "",
          choices ? "form-select" : "form-control",
        );
        if (choices)
          for (const [v, t] of Object.entries(choices))
            control.add(new Option(t, v));
        else control.maxLength = key === "label" ? 40 : 12;
        control.value = field[key];
        control.oninput = () => {
          field[key] =
            key === "decimals" ? Number(control.value) : control.value;
          if (key === "format") {
            if (!["currency", "number"].includes(field.format)) field.unit = "";
            draw();
          }
          sync();
          refresh();
        };
        const row = node("label", title, "d-block mb-2");
        row.append(control);
        box.append(row);
      }
      input("label", "Label");
      if (field.type !== "boolean") {
        const formats = field.type === "string" ? { text: "Text" } : {};
        if (
          field.type === "number" ||
          sample?.numeric ||
          field.format !== "text"
        )
          Object.assign(formats, {
            number: "Number",
            currency: "Currency",
            percent: "Percent · already scaled",
            fraction: "Fraction · multiply by 100",
          });
        input("format", "Format", formats);
        if (field.format !== "text") {
          input(
            "decimals",
            "Decimal places",
            Array.from({ length: 9 }, (_, i) => i),
          );
          if (["number", "currency"].includes(field.format))
            input(
              "unit",
              field.format === "currency"
                ? "Currency code · e.g. EUR"
                : "Unit (optional)",
            );
        }
      }
      refresh();
      box.append(preview);
      if (i)
        box.append(
          button("Move up", () => {
            fields.splice(i - 1, 0, ...fields.splice(i, 1));
            changed();
            draw();
          }),
        );
      box.append(
        button("Remove", () => {
          fields.splice(i, 1);
          replace = null;
          changed();
          draw();
        }),
      );
      if (rows.length)
        box.append(
          button("Replace field", () => {
            replace = field;
            pick();
            dataInspection.scrollIntoView();
          }),
        );
      $("definitions").append(box);
    });
    sync();
  }
  function pick() {
    dataInspection.querySelector("section")?.remove();
    const list = node(
      "section",
      replace
        ? "Replace " + replace.label + " with a " + replace.type + " field"
        : "Select a field",
    );
    for (const r of rows) {
      const row = node("div", "", "border-bottom py-1");
      const select = button(replace ? "Replace" : "Select", () => {
        if (replace) {
          replace.path = r.path;
          replace.parents = r.parents;
          replace = null;
          f.repair.checked = false;
        } else
          fields.push({
            path: r.path,
            parents: r.parents,
            type: r.type,
            id: null,
            label: r.parents.endsWith("o")
              ? parts(r.path).at(-1).slice(0, 40)
              : "Field " + (fields.length + 1),
            format: r.type === "number" ? "number" : "text",
            decimals: 2,
            unit: "",
          });
        changed();
        draw();
        pick();
        $("definitions").lastChild?.querySelector("input").focus();
      });
      select.disabled =
        r.type === "null" ||
        (replace ? replace.type !== r.type : fields.length >= 8);
      row.append(
        select,
        node(
          "bdi",
          parts(r.path).join(" › ") +
            " · " +
            (r.type === "null" ? "Unavailable" : r.type),
        ),
      );
      list.append(row);
    }
    if (replace)
      list.append(
        button("Cancel replacement", () => {
          replace = null;
          pick();
        }),
      );
    dataInspection.append(list);
  }
  function clear() {
    rows = [];
    replace = null;
    dataInspection.replaceChildren();
    draw();
  }
  function show({ content: c, sampled }) {
    dataInspection.textContent =
      "Test only · " + new Date(sampled * 1000).toLocaleString();
    if (c.rows) {
      rows = c.rows;
      if (c.truncated || !rows.length)
        dataInspection.append(
          node("p", "Limited sample. Try a smaller public response."),
        );
      pick();
      draw();
    } else {
      dataInspection.append(
        node(
          "p",
          c.titles.length +
            " eligible · " +
            c.expired +
            " too old · " +
            c.missing +
            " undated skipped · " +
            c.invalid +
            " invalid" +
            (c.future ? " · Future titles skipped" : ""),
        ),
      );
      if (!c.titles.length)
        dataInspection.append(
          node("p", "Check the feed URL or adjust the maximum age."),
        );
      for (const t of c.titles)
        dataInspection.append(
          node(
            "p",
            t.title +
              " · " +
              (t.date === null
                ? "Undated"
                : new Date(t.date * 1000).toLocaleString()),
          ),
        );
    }
  }
  draw();
  return { show, clear, label };
}
