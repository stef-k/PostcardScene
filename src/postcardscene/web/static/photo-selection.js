const selection = document.querySelector("#selection");
const toggle = document.querySelector("#toggle");
const choices = document.querySelector("#choices");
const narrow = matchMedia("(max-width: 991.98px)");
const browse = document.querySelector("#browse");
const bar = toggle.parentElement;
let lastControl;
let origin;
let alignedStart;
let scrolledAway;

function atStart(target) {
  const margin = parseFloat(getComputedStyle(target).scrollMarginTop);
  return Math.abs(target.getBoundingClientRect().top - margin) < 1;
}

// A fragment jump can predate module loading. Focus survives scrolling away.
const initial = document.activeElement;
if (initial.matches("#browse:target, #playback:target")) {
  if (atStart(initial)) alignedStart = initial;
  else {
    // Chrome can replay the fragment between DOMContentLoaded and load.
    scrolledAway = true;
    document.addEventListener("DOMContentLoaded", () => {
      const position = scrollY;
      window.addEventListener("load", () => {
        if (scrolledAway && document.activeElement === initial && atStart(initial)) {
          window.scrollTo(0, position);
        }
      }, {once: true});
    }, {once: true});
  }
}

const startBrowse = document.querySelector("#start-browse button");
startBrowse?.addEventListener("click", () => {
  const roots = browse.querySelector("#open details");
  roots.open = true;
  roots.querySelector("[data-root]").focus();
  document.querySelector("#open").scrollIntoView({block: "start"});
});

export function updateListingControls(busy, stopped) {
  if (startBrowse) {
    startBrowse.parentElement.hidden = Boolean(browse.querySelector("#location") || choices.querySelector("article"));
    startBrowse.disabled = stopped || busy === "browse" || busy === "save";
  }
  // Expanding a pending listing above a new video can push Stop off screen.
  for (const play of browse.querySelectorAll("[data-video], [data-video-preview] form button")) {
    play.disabled = stopped || busy === "list_photos";
  }
  // A concurrent write or preview can advance our own revision before its reply.
  for (const button of browse.querySelectorAll("[data-inspect]")) {
    button.disabled = stopped || Boolean(busy);
  }
}

function align(target) {
  target.scrollIntoView({block: "start", behavior: "instant"});
}

// Keep a jump aligned through reflow until the user moves away. Browser
// scroll anchoring can itself change scrollY when the columns switch.
document.addEventListener("focusin", event => {
  alignedStart = event.target.matches("#selection, #browse, #playback, #videos") ? event.target : null;
});
for (const event of ["wheel", "touchmove", "keydown", "pointerdown"]) {
  window.addEventListener(event, () => {
    alignedStart = null;
    scrolledAway = false;
  }, {passive: true});
}

function updateBar() {
  document.querySelector("#workspace").style.setProperty("--workspace-bar", bar.offsetHeight + "px");
  const target = document.activeElement;
  if (target === alignedStart) align(target);
}
new ResizeObserver(updateBar).observe(bar);
// Viewport reflow can shift the aligned start without resizing the bar.
window.addEventListener("resize", updateBar);
// Switching between static and sticky changes the margin without resizing the bar.
matchMedia("(height > 480px)").onchange = updateBar;

function expand(open) {
  selection.hidden = !open;
  toggle.setAttribute("aria-expanded", String(open));
}

export function reveal(target) {
  expand(true);
  target.focus({preventScroll: target === selection});
  if (target === selection) align(target);
}

function inView(control) {
  const box = control?.getBoundingClientRect();
  return box && box.height && box.top >= bar.getBoundingClientRect().bottom && box.bottom <= innerHeight;
}

function rememberBrowse() {
  // Scrolling by touch or wheel can leave focus many screens away.
  const picks = [...browse.querySelectorAll("[name=pick]")];
  const control = inView(lastControl) ? lastControl : picks.find(inView);
  if (!control) {
    origin = null;
    return;
  }
  const pick = control.closest(".photo-row")?.querySelector("[name=pick]");
  origin = {
    control, top: control.getBoundingClientRect().top,
    list: pick?.closest("#candidates"), index: picks.indexOf(pick), name: pick?.value,
  };
}

function returnTarget() {
  if (!origin) return browse;
  if (origin.control.checkVisibility() && !origin.control.disabled) return origin.control;
  if (origin.list?.checkVisibility()) {
    const picks = [...origin.list.querySelectorAll("[name=pick]")];
    const pick = picks.find(input => input.value === origin.name) ??
      picks[Math.min(origin.index, picks.length - 1)];
    if (pick && origin.control.matches("[data-inspect]")) {
      return pick.closest(".photo-row").querySelector("[data-inspect]") ?? pick;
    }
    if (pick) return pick;
  }
  return document.querySelector("#location") ?? browse;
}

function back(event) {
  event.preventDefault();
  expand(!narrow.matches);
  const target = returnTarget();
  const top = origin?.top;
  origin = null;
  target.focus({preventScroll: true});
  if (top !== undefined && target !== browse && target.id !== "location") {
    window.scrollBy({top: target.getBoundingClientRect().top - top, behavior: "instant"});
    if (inView(target)) return;
  }
  align(target);
}

document.querySelector("#return").onclick = back;
bar.querySelector('[href="#browse"]').onclick = back;
browse.addEventListener("focusin", event => {
  lastControl = event.target;
  origin = null;
});
toggle.onclick = event => {
  if (!selection.hidden && narrow.matches) return back(event);
  // On desktop the listing can continue below the entire summary.
  if (!origin || selection.getBoundingClientRect().bottom <= bar.getBoundingClientRect().bottom) {
    rememberBrowse();
  }
  reveal(selection);
};
narrow.onchange = () => {
  const reviewing = selection.contains(document.activeElement) || Boolean(origin);
  expand(!narrow.matches || reviewing);
  updateBar();
};
expand(!narrow.matches);

function page(group, number) {
  const pages = group.querySelectorAll("[data-page]");
  if (!pages.length) return;
  group.querySelector("details").open = true;
  const current = pages[Math.min(number, pages.length - 1)];
  for (const row of pages) row.hidden = row !== current;
  return current;
}

choices.addEventListener("click", event => {
  const button = event.target.closest("[data-go]");
  if (!button) return;
  const current = page(button.closest("article"), Number(button.dataset.go));
  current.querySelector("button").focus();
});

export function groupAt(folder, picks, recursive = false) {
  return [...choices.querySelectorAll("article")].find(group =>
    group.dataset.path === folder.path && group.dataset.kind === folder.kind &&
    group.dataset.recursive === String(Number(recursive)) &&
    Boolean(group.querySelector("[data-photo]")) === picks);
}

export function checks(folder) {
  const group = groupAt(folder, true);
  const names = new Map();
  for (const button of group?.querySelectorAll("[data-photo]") ?? []) {
    names.set(button.dataset.photo, button.dataset.included);
  }
  for (const input of document.querySelectorAll("[name=pick]")) {
    input.checked = names.has(input.value);
    input.dataset.included = names.get(input.value) ?? "";
    input.nextElementSibling.textContent = input.value +
      (input.dataset.included ? " · Included via folder · Review narrower choices" : "");
  }
  return group;
}

function count(folders, photos) {
  document.querySelector("#counts").textContent =
    folders + (folders === 1 ? " folder" : " folders") + " + " +
    photos + (photos === 1 ? " photo" : " photos");
}

const picks = choices.querySelectorAll("[data-photo]");
count([...choices.querySelectorAll("article")].filter(g => !g.querySelector("details")).length, picks.length);

export function render(data, folder) {
  const active = document.activeElement;
  const group = active.closest("article");
  const controls = active.hasAttribute("data-remove") ? "[data-remove]" : "[data-photo]";
  const index = [...choices.querySelectorAll(controls)].indexOf(active);
  const open = [...choices.querySelectorAll("details[open] [data-page]:not([hidden])")];
  choices.innerHTML = data.html;
  for (const row of open) {
    const prior = row.closest("article");
    const current = groupAt(prior.dataset, true, prior.dataset.recursive === "1");
    if (current) page(current, Number(row.dataset.page));
  }
  checks(folder);
  count(data.folders, data.count);
  if (index >= 0) {
    const buttons = choices.querySelectorAll(controls);
    const next = buttons[Math.min(index, buttons.length - 1)];
    if (next?.dataset.photo) {
      page(next.closest("article"), Number(next.closest("[data-page]").dataset.page));
    }
    (next ?? choices.querySelector("[data-remove]") ?? selection).focus();
  } else if (group || active.closest("[data-decision]")) {
    selection.focus();
  }
}

export function togglePhotos(load) {
  const panel = document.querySelector("#candidates");
  if (!panel.children.length) load();
  else {
    panel.hidden = !panel.hidden;
    document.querySelector("#list").setAttribute("aria-expanded", String(!panel.hidden));
  }
}
