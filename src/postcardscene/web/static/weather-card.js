// Presentation-only values. The same renderer runs in both trusted documents and previews.
const WeatherCard = (() => {
  const defaults = {
    units: "C",
    place: true,
    icon: true,
    today: true,
    humidity: false,
  };
  const symbols = {
    Clear: "☀",
    "Mainly clear": "☀",
    "Partly cloudy": "⛅",
    Overcast: "☁",
    Fog: "≋",
    Drizzle: "☂",
    "Freezing drizzle": "❄",
    Rain: "☂",
    "Freezing rain": "❄",
    Snow: "❄",
    Showers: "☂",
    "Snow showers": "❄",
    Thunderstorm: "ϟ",
    Wind: "≋",
    Sleet: "❄",
  };
  function degrees(n, units) {
    // Scale the decimal representation before conversion to avoid binary half ties.
    const [whole, fraction = ""] = Math.abs(n).toString().split(".");
    if (String(n).includes("e")) return (units === "F" ? 32 : 0) + "°" + units;
    const scale = 10n ** BigInt(fraction.length);
    const v = BigInt(whole + fraction) * (n < 0 ? -1n : 1n);
    const a = units === "F" ? v * 9n + 160n * scale : v * 5n;
    const rounded = ((a < 0n ? -a : a) * 2n + 5n * scale) / (10n * scale);
    return (a < 0n ? -rounded : rounded) + "°" + units;
  }
  function today(zone) {
    return new Intl.DateTimeFormat("sv-SE", {
      timeZone: zone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date());
  }
  function sample() {
    return {
      sample: true,
      place: "Sample · Fiction Bay",
      temperature: 18,
      condition: "Clear",
      humidity: 62,
      zone: "UTC",
      daily: {
        [today("UTC")]: { range: [12, 21], condition: "Partly cloudy" },
      },
    };
  }
  function lines(b, opts) {
    const date = today(b.zone),
      day = opts.today && b.daily?.[date];
    const format = (n) => degrees(n, opts.units);
    const label = new Date(date + "T12:00Z").toLocaleDateString("en-GB", {
      day: "numeric",
      month: "short",
      timeZone: "UTC",
    });
    const supplier =
      b.supplier === "pirate"
        ? "pirateweather.net · docs.pirateweather.net/en/latest/DataSources/"
        : "open-meteo.com · creativecommons.org/licenses/by/4.0/";
    return {
      place: opts.place && b.place,
      temperature: format(b.temperature),
      condition: b.condition || "Conditions unknown",
      icon: opts.icon && symbols[b.condition],
      humidity:
        opts.humidity && b.humidity != null && "Humidity " + b.humidity + "%",
      today: day && (day.range || day.condition) && "Today · " + label,
      daily: day?.condition,
      range:
        day?.range &&
        "H " + format(day.range[1]) + "  L " + format(day.range[0]),
      credit: b.sample
        ? "Sample · Fictional forecast"
        : (b.stale ? "Stale · " : "") +
          (b.backup ? "Backup · " : "") +
          "Forecast · " +
          supplier +
          " · adapted",
      location:
        !b.sample && "Place · open-meteo.com / GeoNames · geonames.org/export/",
    };
  }
  function planner(ctx, w, h, short, above) {
    const pad = Math.min(w, h) * 0.05,
      width = w - 2 * pad;
    const font = (size, bold) => (bold ? "bold " : "") + size + "px sans-serif";
    function fits(text, space) {
      const m = ctx.measureText(text);
      return (
        Math.max(m.width, m.actualBoundingBoxRight) +
          Math.max(0, m.actualBoundingBoxLeft) <=
        space
      );
    }
    function wrap(text) {
      const lines = [];
      let line = "";
      for (const word of text.split(/(?<=[ /.-])/)) {
        if (line && !fits(line + word, width)) {
          lines.push(line.trim());
          line = "";
        }
        line += word;
      }
      return [...lines, line.trim()];
    }
    return function tryLayout(info, size, large, ellipsis) {
      const output = [],
        wide = info.today && w >= 2 * h;
      const space = wide ? width / 2 : width;
      let y = pad,
        x = pad,
        truncated = false;
      function row(text, big = false, span = space) {
        if (!text) return true;
        const px = big ? large : size;
        ctx.font = font(px, big);
        if (!fits(text, span)) return false;
        const m = ctx.measureText(text);
        const left = x + Math.max(0, m.actualBoundingBoxLeft);
        const baseline = y + Math.max(px, m.actualBoundingBoxAscent);
        output.push([ctx.font, text, left, baseline]);
        y = Math.max(y + px * 1.25, baseline + m.actualBoundingBoxDescent);
        return y <= h - pad;
      }
      if (info.panel) {
        if (!row(info.label)) return null;
        if (info.title) {
          ctx.font = font(large, true);
          const parts = Array.from(
            new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(
              info.title,
            ),
            (s) => s.segment,
          );
          for (let n = 0; parts.length && n < info.limit; n++) {
            let line = "";
            while (parts.length && fits(line + parts[0], space))
              line += parts.shift();
            if (parts.length && n === info.limit - 1) {
              if (!ellipsis) return null;
              const letters = Array.from(
                new Intl.Segmenter().segment(line),
                (s) => s.segment,
              );
              while (letters.length && !fits(letters.join("") + "…", space))
                letters.pop();
              if (!letters.join("").trim()) return null;
              line = letters.join("") + "…";
              truncated = true;
            }
            if (!line.trim() || !row(line.trim(), true)) return null;
            if (truncated) break;
          }
        } else if (!row(info.value, true)) return null;
        ctx.font = font(size, false);
        for (const line of wrap(info.credit)) if (!row(line)) return null;
        if (
          above.some(
            ([a, b, c, d]) =>
              a < w - pad && a + c > pad && b < y && b + d > pad,
          )
        )
          return null;
        return { output, truncated };
      }
      if (info.place && !row(info.place)) {
        if (!ellipsis || output.length) return null;
        let place = "";
        for (const { segment } of new Intl.Segmenter(undefined, {
          granularity: "grapheme",
        }).segment(info.place)) {
          if (!fits(place + segment + "…", space)) break;
          place += segment;
        }
        if (!place || !row(place + "…")) return null;
        truncated = true;
      }
      if (
        !row((info.icon ? info.icon + "︎ " : "") + info.temperature, true) ||
        !row(info.condition) ||
        !row(info.humidity)
      )
        return null;
      const bottom = y;
      if (wide) {
        x += space;
        y = pad;
      }
      if (
        info.today &&
        (!row(info.today) || !row(info.daily) || !row(info.range))
      )
        return null;
      x = pad;
      y = Math.max(y, bottom) + size * 0.25;
      const creditTop = y;
      ctx.font = font(size, false);
      for (const line of [info.credit, info.location]
        .filter(Boolean)
        .flatMap(wrap))
        if (!row(line, false, width)) return null;
      if (
        above.some(
          ([a, b, c, d]) =>
            a < w - pad && a + c > pad && b < y && b + d > creditTop,
        )
      )
        return null;
      return { output, truncated };
    };
  }
  function paint(node, layer, [x, y, w, h], short, higher) {
    const b = layer.weather;
    layer.warning = "";
    if (!b) return "unavailable";
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d");
    if (!ctx) return "unavailable";
    const fit = planner(
      ctx,
      w,
      h,
      short,
      higher.map(([a, b, c, d]) => [a - x, b - y, c, d]),
    );
    const info = b.panel
        ? {
            ...b,
            limit: layer.muted ? 2 : 3,
            credit: (b.stale ? "Stale · " : "") + b.credit,
          }
        : lines(b, layer.configuration || defaults),
      omitted = [];
    for (const drop of [
      "humidity",
      "daily",
      "today",
      "icon",
      "place",
      "condition",
      null,
    ]) {
      if (drop === "place" && layer.mandatory) continue;
      if (drop && !info[drop]) continue;
      for (const ellipsis of [false, true]) {
        if (ellipsis && !info.title && (layer.mandatory || !info.place)) break;
        const min = Math.ceil(short * 0.02),
          max = Math.ceil(short * 0.03);
        for (
          let large = Math.ceil(short * 0.06);
          large >= Math.ceil(short * 0.04);
          large--
        ) {
          const size = Math.max(
            min,
            max - Math.ceil((Math.ceil(short * 0.06) - large) / 2),
          );
          if (info.panel && ellipsis && large > Math.ceil(short * 0.04))
            continue;
          const plan = fit(
            info,
            size,
            layer.muted && info.panel ? size : large,
            ellipsis,
          );
          if (!plan) continue;
          ctx.fillStyle = layer.muted ? "#888" : "white";
          for (const [font, text, left, baseline] of plan.output) {
            ctx.font = font;
            ctx.fillText(text, left, baseline);
          }
          if (plan.truncated)
            omitted.push(info.title ? "end of headline" : "full place name");
          if (omitted.length)
            layer.warning =
              "Omitted " + omitted.join(", ") + ". Resize or reorder.";
          canvas.setAttribute(
            "aria-label",
            plan.output.map((line) => line[1]).join(" · "),
          );
          canvas.style.display = "block";
          node.replaceChildren(canvas);
          return "ready";
        }
      }
      if (info.panel) break;
      if (drop) {
        omitted.push(drop === "daily" ? "daily condition" : drop);
        info[drop] = null;
      }
    }
    canvas.width = 0;
    layer.warning = b.panel
      ? "Panel or credit cannot fit. Resize or reorder."
      : layer.mandatory
        ? "Full location, temperature and credits cannot fit."
        : "Weather or credit cannot fit. Resize or reorder.";
    return "unavailable";
  }
  // A monotonic deadline belongs to this receipt, even for an identical forecast.
  function reader(repaint) {
    let timer,
      signature,
      seq = 0;
    return (packet, base = performance.now()) => {
      const id = ++seq;
      clearTimeout(timer);
      function update() {
        if (seq !== id) return;
        const elapsed = performance.now() - base;
        const remaining = packet?.remaining * 1000 - elapsed;
        const fresh = packet?.fresh * 1000 - elapsed;
        const b =
          remaining > 0 && packet.weather
            ? { ...packet.weather, stale: !(fresh > 0) }
            : null;
        const key = JSON.stringify([
          b,
          b && !b.panel && today(b.zone),
          packet?.units,
        ]);
        if (signature !== key) {
          signature = key;
          repaint(b, packet);
        }
        if (b)
          timer = setTimeout(
            update,
            Math.max(
              1,
              Math.min(remaining, fresh > 0 ? fresh : Infinity, 1000),
            ),
          );
      }
      update();
    };
  }
  return { defaults, paint, sample, reader, today, degrees };
})();
