import {previewActive} from "./video-preview.js";

const selection = document.querySelector("#selection");
const toggle = document.querySelector("#toggle");
const choices = document.querySelector("#choices");
const narrow = matchMedia("(max-width: 991.98px)");
let origin = null;

function expand(open) {
  selection.hidden = !open;
  toggle.setAttribute("aria-expanded", String(open));
}

export function reveal(target) {
  expand(true);
  target.focus();
}

function back() {
  expand(!narrow.matches);
  (origin?.isConnected ? origin : document.querySelector("#browse")).focus();
}

document.querySelector("#return").onclick = back;
document.querySelector("#browse").addEventListener("focusin", event => {
  origin = event.target;
});
toggle.onclick = () => {
  if (!selection.hidden && narrow.matches) back();
  else reveal(selection);
};
narrow.onchange = () => expand(!narrow.matches || previewActive());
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
  if (active.matches("[data-video]")) {
    const next = groupAt(group.dataset, false, group.dataset.recursive === "1");
    const button = next?.querySelector("[data-video]");
    if (button && next.id === group.id) {
      button.parentElement.querySelector("[role=status]").textContent =
        active.parentElement.querySelector("[role=status]").textContent;
      button.focus({preventScroll:true});
    } else selection.focus();
  } else if (index >= 0) {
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
