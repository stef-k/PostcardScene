// Logical pixel geometry shared by the trusted document and inert editor.
const SceneLayout = (() => {
  function map([x, y, w, h], width, height) {
    const edge = (unit, size) => Math.floor((unit * size + 5000) / 10000);
    const left = edge(x, width),
      top = edge(y, height);
    return [left, top, edge(x + w, width) - left, edge(y + h, height) - top];
  }
  function position(node, [x, y, w, h]) {
    Object.assign(node.style, {
      position: "absolute",
      left: x + "px",
      top: y + "px",
      width: w + "px",
      height: h + "px",
      overflow: "hidden",
      boxSizing: "border-box",
    });
  }
  function covered([x, y, w, h], above) {
    const xs = [x],
      ys = [y];
    for (const [a, b, c, d] of above) {
      xs.push(a, a + c);
      ys.push(b, b + d);
    }
    return xs.every(
      (i) =>
        i < x ||
        i >= x + w ||
        ys.every(
          (j) =>
            j < y ||
            j >= y + h ||
            above.some(
              ([a, b, c, d]) => a <= i && i < a + c && b <= j && j < b + d,
            ),
        ),
    );
  }
  function text(panel, body, w, h, short) {
    const padding = Math.min(w, h) * 0.05;
    const node = document.createElement("div");
    panel.replaceChildren(node);
    position(node, [padding, padding, w - 2 * padding, h - 2 * padding]);
    Object.assign(node.style, {
      // Measure the natural line boxes in target pixels. Ink (e.g. Ό, j)
      // may extend into the inset. Only the placement clips paint.
      overflow: "visible",
      height: "auto",
      minWidth: "min-content",
      color: "white",
      fontFamily: "sans-serif",
      lineHeight: "1.25",
      whiteSpace: "pre-wrap",
      overflowWrap: "anywhere",
      textAlign: "left",
    });
    const layout = getComputedStyle(node);
    const fits = () =>
      parseFloat(layout.height) <= h - 2 * padding &&
      parseFloat(layout.width) <= w - 2 * padding &&
      parseFloat(layout.width) > 0;
    node.textContent = body;
    for (
      let size = Math.ceil(short * 0.04);
      size >= Math.max(1, Math.ceil(short * 0.02));
      size--
    ) {
      node.style.fontSize = size + "px";
      if (fits()) return "ready";
    }
    const parts = Array.from(
      new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(body),
      (item) => item.segment,
    );
    node.textContent = "…";
    if (!fits()) return "unavailable";
    let low = 0,
      high = parts.length;
    while (low + 1 < high) {
      const n = Math.floor((low + high) / 2);
      node.textContent = parts.slice(0, n).join("") + "…";
      if (fits()) low = n;
      else high = n;
    }
    node.textContent = parts.slice(0, low).join("") + "…";
    return "truncated";
  }
  function media(node, layer, w, h) {
    const horizontal = layer.kind !== "photo_strip" || w >= h;
    const n = layer.cells.length;
    layer.cells.forEach(({ element, width, height }, i) => {
      const cell = document.createElement("div");
      node.append(cell);
      const edge = (k) => Math.round((k * (horizontal ? w : h)) / n);
      const span = edge(i + 1) - edge(i);
      const cw = horizontal ? span : w,
        ch = horizontal ? h : span;
      position(cell, [
        horizontal ? edge(i) : 0,
        horizontal ? 0 : edge(i),
        cw,
        ch,
      ]);
      const scale = (layer.fit === "cover" ? Math.max : Math.min)(
        cw / width,
        ch / height,
      );
      layer.cells[i].upscaled = scale > 1;
      position(element, [
        (cw - width * scale) / 2,
        (ch - height * scale) / 2,
        width * scale,
        height * scale,
      ]);
      element.style.maxWidth = "none";
      element.draggable = false;
      cell.append(element);
    });
  }
  function paint(root, layers, width, height, update = false) {
    const boxes = layers.map((layer) => map(layer.box, width, height));
    const opaque = [];
    const states = [];
    for (let i = layers.length - 1; i >= 0; i--) {
      const layer = layers[i],
        box = boxes[i];
      const node = layer.node;
      const weather = ["weather", "headlines", "mapped_value"].includes(
        layer.kind,
      );
      if (!node.isConnected) root.append(node);
      if (!update || weather) node.replaceChildren();
      node.hidden = false;
      position(node, box);
      const panel = weather || layer.kind === "text_panel";
      Object.assign(node.style, {
        zIndex: String(i),
        background: panel ? "rgba(0,0,0," + layer.opacity / 100 + ")" : "black",
        opacity: panel ? "1" : String(layer.opacity / 100),
      });
      let state = "ready";
      if (weather)
        state = WeatherCard.paint(
          node,
          layer,
          box,
          Math.min(width, height),
          boxes.slice(i + 1),
        );
      else if (update) state = layer.previousState;
      else if (panel && layer.enabled !== false)
        state = text(node, layer.body, box[2], box[3], Math.min(width, height));
      else if (layer.cells.length) media(node, layer, box[2], box[3]);
      else state = "unavailable";
      layer.previousState = state;
      if (state === "unavailable") node.hidden = true;
      else {
        if (covered(box, opaque)) state = "covered";
        if (layer.opacity === 100) opaque.push(box);
      }
      states[i] = state;
    }
    return states;
  }
  function fade(node) {
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches)
      return node.animate([{ opacity: 0 }, { opacity: 1 }], {
        duration: 300,
        easing: "linear",
      });
  }
  return { map, position, covered, text, paint, fade };
})();
