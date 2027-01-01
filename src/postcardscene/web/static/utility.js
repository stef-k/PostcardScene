// Both surfaces consume the same complete ordered view. No network access here.
const Utility = (() => {
  const fallback = [{ kind: "clock" }, { kind: "date" }];

  function labels(rows) {
    const places = rows.map((r) => r.identity).filter(Boolean);
    const variants = new Map(places.map((p) => [p, p.base]));
    function groups() {
      const collisions = new Map();
      for (const [p, [, key]] of variants) {
        if (!collisions.has(key)) collisions.set(key, []);
        collisions.get(key).push(p);
      }
      return [...collisions.values()].filter((g) => g.length > 1);
    }
    for (const group of groups())
      for (const p of group) variants.set(p, p.region);
    for (const group of groups()) {
      for (const p of group) {
        let qualifier = " · GeoNames #" + p.geo;
        const same = group.filter((q) => q.geo === p.geo);
        if (same.length > 1) {
          let length = 4;
          while (
            length < 64 &&
            new Set(same.map((q) => q.code.slice(0, length))).size < same.length
          )
            length++;
          qualifier += " · Source " + p.code.slice(0, length);
        }
        variants.set(
          p,
          variants.get(p).map((v) => v + qualifier),
        );
      }
    }
    for (const group of groups()) for (const p of group) variants.delete(p);
    return rows.map((r) => variants.get(r.identity)?.[0]);
  }

  function offline(kind, text, width, short) {
    const clock = kind === "clock";
    const node = document.createElement(clock ? "time" : "div");
    if (!clock) node.id = "date";
    node.textContent = text;
    const ctx = document.createElement("canvas").getContext("2d");
    const floor = Math.ceil(short * (clock ? 0.03 : 0.02));
    for (
      let px = Math.ceil(short * 0.024 * (clock ? 1.65 : 1));
      px >= floor;
      px--
    ) {
      ctx.font = px + "px system-ui, sans-serif";
      const words = text.split(" ");
      let lines = 1,
        line = "",
        max = 0,
        above = 0,
        below = 0;
      for (const word of words) {
        const candidate = line ? line + " " + word : word;
        if (line && ctx.measureText(candidate).width > width) {
          lines++;
          line = word;
        } else line = candidate;
        const m = ctx.measureText(line);
        max = Math.max(max, m.width, m.actualBoundingBoxRight);
        above = Math.max(above, m.actualBoundingBoxAscent);
        below = Math.max(below, m.actualBoundingBoxDescent);
      }
      if (max > width && px > floor) continue;
      const lineHeight = Math.ceil(Math.max(px * 1.35, above + below));
      Object.assign(node.style, {
        font: px + "px/" + lineHeight + "px system-ui, sans-serif",
        fontVariantNumeric: "tabular-nums",
        maxWidth: Math.max(width, Math.ceil(max)) + "px",
        textAlign: "center",
        color: "#777",
      });
      return { node, height: lines * lineHeight, width: Math.ceil(max) };
    }
  }

  function layout(group, rows, w, h, zone, notes) {
    const short = Math.min(w, h),
      gap = Math.ceil(short * 0.01);
    const width = Math.floor(w * 0.76),
      height = Math.floor(h * 0.76);
    const cardWidth = Math.floor(w * 0.6);
    const names = labels(rows),
      mandatory = rows.filter((r) => r.kind === "weather").length > 1;
    const now = new Date();
    const text = {
      clock: now.toLocaleTimeString("en-GB", {
        timeZone: zone,
        hour: "2-digit",
        minute: "2-digit",
        hourCycle: "h23",
      }),
      date: now.toLocaleDateString("en-GB", {
        timeZone: zone,
        dateStyle: "full",
      }),
    };
    const fixed = (kind) => offline(kind, text[kind], width, short);
    let stack = new Map(),
      used = 0;
    let cards = [];
    rows.forEach((row, i) => {
      if (["clock", "date"].includes(row.kind)) {
        const item = fixed(row.kind);
        stack.set(i, item.node);
        used += item.height;
      } else if (row.weather && (names[i] || row.weather.panel)) cards.push(i);
      else if (row.weather) notes[i] = "Missing or ambiguous location.";
    });
    while (cards.length) {
      const slot = Math.floor(
        Math.min(
          h * 0.4,
          (height - used - gap * (stack.size + cards.length - 1)) /
            cards.length,
        ),
      );
      const trial = new Map();
      let failed;
      for (const i of cards) {
        const row = rows[i],
          node = document.createElement("div");
        const layer = {
          muted: true,
          mandatory,
          weather: { ...row.weather, place: names[i] },
          configuration: {
            ...row.options,
            place: mandatory || row.options.place,
          },
        };
        if (
          slot <= 0 ||
          WeatherCard.paint(node, layer, [0, 0, cardWidth, slot], short, []) !==
            "ready"
        )
          failed = i;
        else trial.set(i, node);
        notes[i] = layer.warning || (slot <= 0 ? "No space for Weather." : "");
      }
      if (failed === undefined) {
        for (const [i, node] of trial) stack.set(i, node);
        break;
      }
      for (const node of trial.values()) node.firstChild.width = 0;
      cards = cards.filter((i) => i !== failed);
    }
    let scale = 1;
    if (
      !stack.size ||
      used + gap * (stack.size - 1) > height ||
      [...stack.values()].some((n) => parseFloat(n.style.maxWidth) > width)
    ) {
      // Unavailable rows may have no fit note. Keep the overall note after every row.
      notes[rows.length] =
        "No component can display. Showing the built-in Clock and Date temporarily. Your saved list stays unchanged.";
      const pair = fallback.map((r) => fixed(r.kind));
      scale = Math.min(
        1,
        width / Math.max(...pair.map((p) => p.width)),
        height / (pair[0].height + pair[1].height + gap),
      );
      stack = new Map(pair.map((p, i) => [i, p.node]));
      if (scale * parseFloat(pair[1].node.style.fontSize) < 1) stack.clear();
    }
    group.style.gap = gap + "px";
    group.style.zoom = scale || 1;
    group.replaceChildren(...[...stack.keys()].sort().map((i) => stack.get(i)));
  }

  function mount(group, report = () => {}) {
    Object.assign(group.style, {
      position: "absolute",
      display: "flex",
      flexDirection: "column",
      alignItems: "center",
      width: "max-content",
    });
    const motion = group.animate(
      [
        [0, 0],
        [100, 18],
        [82, 100],
        [0, 82],
        [0, 0],
      ].map(([x, y]) => ({
        left: x + "%",
        top: y + "%",
        transform: "translate(" + -x + "%," + -y + "%)",
      })),
      { duration: 256000, iterations: Infinity },
    );
    let signature, timer, view, notes;
    function tick() {
      if (!view) return;
      const { rows, w, h, zone, base } = view;
      const now = performance.now();
      let delay = 1000;
      const live = rows.map(({ packet, ...row }) => {
        if (!packet?.weather) return row;
        // Preview can retain packets from different rounds while checks finish.
        const elapsed = now - (packet.checkedAt ?? base);
        const remaining = Math.min(2000, packet.remaining * 1000) - elapsed;
        if (!(remaining > 0)) return row;
        const fresh = packet.fresh * 1000 - elapsed;
        delay = Math.min(delay, remaining, fresh > 0 ? fresh : Infinity);
        return {
          ...row,
          weather: { ...packet.weather, stale: !(fresh > 0) },
          day: !packet.weather.panel && WeatherCard.today(packet.weather.zone),
        };
      });
      const next = JSON.stringify([
        live,
        w,
        h,
        zone,
        Math.floor(new Date().getTime() / 60000),
      ]);
      if (next !== signature) {
        notes = [];
        layout(group, live, w, h, zone, notes);
        signature = next;
      }
      report(notes, live);
      clearTimeout(timer);
      timer = setTimeout(tick, Math.max(1, delay));
    }
    return {
      motion,
      tick,
      show(value) {
        view = value;
        tick();
      },
      clear() {
        clearTimeout(timer);
        signature = view = null;
        group.replaceChildren();
      },
    };
  }
  return { mount, labels };
})();
