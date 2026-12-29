const byId = (id) => document.getElementById(id);
const clamp = (v, min, max) => Math.max(min, Math.min(max, v));
const points = (a, b) => [a, Math.round((a + b) / 2), b];
function axis(a, length, delta, edge, refs, snap) {
  const b = a + length;
  const min = edge === 1 ? a + 1000 - b : -a,
    max = edge === -1 ? length - 1000 : 10000 - b;
  let shift = clamp(Math.round(delta), min, max);
  if (snap) {
    const moving = edge ? [edge === 1 ? b : a] : points(a, b);
    let best = 101,
      chosen = shift;
    for (const [x, w] of refs) {
      for (const target of points(x, x + w)) {
        for (const start of moving) {
          const trial = target - start,
            distance = Math.abs(trial - shift);
          if (trial >= min && trial <= max && distance < best) {
            best = distance;
            chosen = trial;
          }
        }
      }
    }
    shift = chosen;
  }
  return [a + (edge === 1 ? 0 : shift), length + edge * shift];
}
export function geometry({ get, commit, select, draw, notify, released }) {
  let drag,
    arranging = false,
    dirty = false;
  const view = byId("view"),
    boxes = byId("boxes"),
    fields = [];
  const button = (name, action) => {
    const btn = document.createElement("button");
    btn.textContent = name;
    btn.className = "btn btn-theme";
    btn.onclick = action;
    return btn;
  };
  function change(index, delta) {
    const box = [...get().layer.box];
    box[index] = clamp(
      box[index] + delta,
      index < 2 ? 0 : 1000,
      10000 - box[(index + 2) % 4],
    );
    commit(box);
  }
  for (const [i, name] of ["X", "Y", "Width", "Height"].entries()) {
    const label = document.createElement("label"),
      row = document.createElement("div"),
      input = document.createElement("input");
    row.className = "tools";
    input.inputMode = "decimal";
    input.setAttribute("aria-label", name + " percent");
    input.size = 7;
    input.oninput = () => {
      dirty = true;
      input.setCustomValidity("");
    };
    fields.push(input);
    label.append(name + " ", input);
    row.append(
      label,
      button("−1%", () => change(i, -100)),
      button("+1%", () => change(i, 100)),
    );
    for (const btn of row.querySelectorAll("button"))
      btn.setAttribute("aria-label", name + " " + btn.textContent);
    byId("numbers").append(row);
  }
  for (const [i, name] of [
    "Left",
    "Center",
    "Right",
    "Top",
    "Middle",
    "Bottom",
  ].entries()) {
    byId("align").append(
      button(name, () => {
        const box = [...get().layer.box],
          k = Number(i >= 3);
        box[k] = Math.round(((10000 - box[k + 2]) * (i % 3)) / 2);
        commit(box);
      }),
    );
  }
  function reset() {
    if (dirty) queueMicrotask(released);
    dirty = false;
    fields.forEach((f, i) => {
      f.value = get().layer.box[i] / 100;
      f.setCustomValidity("");
    });
  }
  byId("apply").onclick = () => {
    const box = fields.map((f) =>
      /^\d{1,3}(\.\d{1,2})?$/.test(f.value)
        ? Math.round(Number(f.value) * 100)
        : NaN,
    );
    const bad = box.findIndex(
      (v, i) =>
        !Number.isFinite(v) ||
        v < (i < 2 ? 0 : 1000) ||
        v > (i < 2 ? 9000 : 10000 - box[i - 2]),
    );
    if (bad >= 0) {
      const f = fields[bad];
      f.setCustomValidity(
        "Use up to two decimals and stay inside the viewport.",
      );
      f.focus();
      f.reportValidity();
      return;
    }
    commit(box);
  };
  byId("cancel").onclick = reset;
  function cancel() {
    if (!drag) return;
    const saved = drag;
    drag = null;
    saved.layer.box = saved.box;
    view.classList.remove("dragging");
    draw();
    released();
  }
  function start(e, index, corner = "") {
    if (dirty || !e.isPrimary || e.button !== 0 || drag) return;
    if (index !== get().index) {
      select(index);
      return;
    }
    if (
      (e.pointerType === "touch" && !arranging) ||
      get().layer.widget?.kind === "web_view"
    )
      return;
    const layer = get().layer;
    drag = {
      layer,
      box: layer.box,
      corner,
      x: e.clientX,
      y: e.clientY,
      id: e.pointerId,
      rect: view.getBoundingClientRect(),
    };
    view.setPointerCapture(e.pointerId);
    view.classList.add("dragging");
  }
  view.onpointermove = (e) => {
    if (!drag || drag.id !== e.pointerId) return;
    const { layer, box, x, y, corner, rect } = drag;
    const refs = [
      [0, 0, 10000, 10000],
      ...get()
        .layers.filter((l) => l !== layer)
        .reverse()
        .map((l) => l.box),
    ];
    const next = [];
    for (let i = 0; i < 2; i++) {
      const delta = i
        ? (e.clientY - y) / rect.height
        : (e.clientX - x) / rect.width;
      const edge = corner ? (corner.includes(i ? "n" : "w") ? -1 : 1) : 0;
      [next[i], next[i + 2]] = axis(
        box[i],
        box[i + 2],
        delta * 10000,
        edge,
        refs.map((b) => [b[i], b[i + 2]]),
        byId("snap").checked,
      );
    }
    layer.box = next;
    draw();
  };
  view.onpointerup = (e) => {
    if (!drag || drag.id !== e.pointerId) return;
    const next = drag.layer.box,
      original = drag.box;
    drag.layer.box = original;
    drag = null;
    view.classList.remove("dragging");
    if (String(next) !== String(original)) commit(next);
    else released();
  };
  view.onlostpointercapture =
    view.onpointercancel =
    byId("cancelDrag").onclick =
      cancel;
  window.addEventListener(
    "pointerdown",
    (e) => {
      if (drag && drag.id !== e.pointerId) cancel();
    },
    true,
  );
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape") cancel();
  });
  window.addEventListener("pagehide", cancel);
  new ResizeObserver(() => {
    cancel();
    draw();
  }).observe(view);
  byId("arrange").onclick = () => {
    arranging = !arranging;
    byId("arrange").textContent = arranging ? "Done" : "Arrange";
    byId("scroll").classList.toggle("large", arranging);
    draw();
  };
  function render(width, height) {
    const { layers, index, layer } = get();
    const focus = boxes.contains(document.activeElement);
    boxes.replaceChildren();
    const scale = view.getBoundingClientRect().width / width;
    layers.forEach((l, i) => {
      const b = button("", () => select(i));
      b.className = "box" + (index === i ? " selected" : "");
      b.setAttribute("aria-label", l.widget?.name || "Empty layer " + (i + 1));
      const [x, y, w, h] = SceneLayout.map(l.box, width, height).map(
        (n) => n * scale + "px",
      );
      Object.assign(b.style, { left: x, top: y, width: w, height: h });
      b.onpointerdown = (e) => start(e, i);
      b.onkeydown = (e) => {
        const dir = ["ArrowLeft", "ArrowUp", "ArrowRight", "ArrowDown"].indexOf(
          e.key,
        );
        if (dir < 0 || l.widget?.kind === "web_view") return;
        e.preventDefault();
        if (dirty || drag) return;
        if (i !== index) select(i);
        else change(dir % 2, dir < 2 ? -100 : 100);
      };
      boxes.append(b);
    });
    if (focus && !drag) boxes.children[index].focus({ preventScroll: true });
    if (layer.widget?.kind !== "web_view" && arranging) {
      const [x, y, w, h] = SceneLayout.map(layer.box, width, height);
      for (const corner of ["nw", "ne", "sw", "se"]) {
        const b = button("", () => fields[2].focus());
        b.className = "handle";
        b.setAttribute("aria-label", "Resize " + corner);
        b.style.left = (x + (corner.includes("e") ? w : 0)) * scale + "px";
        b.style.top = (y + (corner.includes("s") ? h : 0)) * scale + "px";
        b.onpointerdown = (e) => start(e, index, corner);
        boxes.append(b);
      }
    }
    byId("guide").textContent = drag
      ? layer.box.map((v) => v / 100 + "%").join(" / ")
      : "";
    if (!drag)
      notify(
        (layer.widget?.name || "Empty") +
          " · " +
          layer.box.map((v) => v / 100 + "%").join(" / ") +
          " · layer " +
          (index + 1),
      );
  }
  return { render, reset, cancel, busy: () => dirty || !!drag };
}

export function protectBounds(editor, busy, warn) {
  const remind = () => warn("Apply or cancel the current bounds first.");
  editor.addEventListener(
    "click",
    (e) => {
      if (
        !busy() ||
        e.target.closest("#numbers input,#apply,#cancel,#cancelDrag")
      )
        return;
      e.preventDefault();
      e.stopPropagation();
      remind();
    },
    true,
  );
  // Native keyboard selection can fire change without a preceding click.
  return function blockChange(selector, previous) {
    if (!busy()) return false;
    selector.value = previous;
    remind();
    return true;
  };
}
