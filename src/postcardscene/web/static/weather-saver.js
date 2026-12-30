import { snapshots } from "./weather-preview.js";
const form = document.getElementById("saver-form"),
  f = form.elements;
const group = document.getElementById("group"),
  status = document.getElementById("saver-status");
const [clock, date, panel] = group.children;
const cache = snapshots(form.action, f.csrf_token.value, draw);
const frame = group.parentElement;
const wrapper = frame.parentElement;
Object.assign(frame.style, {
  width: "1920px",
  height: "1080px",
  position: "absolute",
  transformOrigin: "top left",
});
Object.assign(wrapper.style, { aspectRatio: "16/9" });
Object.assign(group.style, {
  position: "absolute",
  width: "max-content",
  textAlign: "center",
  color: "#888",
  transformOrigin: "top left",
  font: "26px/1.35 sans-serif",
});
clock.style.fontSize = "43px";
function resize() {
  frame.style.scale = wrapper.clientWidth / 1920;
}
new ResizeObserver(resize).observe(wrapper);
group.animate(
  [
    { left: "7%", top: "7%", translate: "0 0" },
    { left: "93%", top: "22%", translate: "-100% -18%" },
    { left: "77%", top: "93%", translate: "-82% -100%" },
    { left: "7%", top: "77%", translate: "0 -82%" },
    { left: "7%", top: "7%", translate: "0 0" },
  ],
  { duration: 256000, iterations: Infinity },
);
function draw() {
  const key = f.binding.value;
  const e = key ? cache.get({ source: key }) : null;
  panel.replaceChildren();
  const l = {
    weather: e?.value,
    muted: true,
    configuration: { ...WeatherCard.defaults, units: f.units.value },
  };
  WeatherCard.paint(panel, l, [0, 0, 1152, 432], 1080, []);
  status.textContent = [e?.message, l.warning].filter(Boolean).join(" · ");
}
function tick() {
  const now = new Date(),
    timeZone = form.dataset.zone;
  clock.textContent = now.toLocaleTimeString("en-GB", {
    timeZone,
    hour: "2-digit",
    minute: "2-digit",
  });
  date.textContent = now.toLocaleDateString("en-GB", {
    timeZone,
    dateStyle: "full",
  });
}
tick();
setInterval(tick, 1000);
function refresh() {
  f.confirm.checked = false;
  cache.load([f.binding.value]);
  draw();
}
refresh();
f.binding.onchange = () => {
  cache.clear();
  refresh();
};
f.units.onchange = refresh;
form.onsubmit = async (e) => {
  e.preventDefault();
  try {
    const reply = await fetch(form.action, {
      method: "POST",
      body: new URLSearchParams(new FormData(form)),
      redirect: "error",
    });
    const result = await reply.json();
    if (result.location) {
      location.hash = "saver";
      location.reload();
    } else status.textContent = result.message;
  } catch {
    status.textContent = "Save uncertain. Reload and verify settings.";
  }
};
