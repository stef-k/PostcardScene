const root = document.documentElement;
const toggle = document.querySelector("#theme-toggle");
const preferenceKey = "postcardscene.control-theme";

function applyTheme(theme) {
  root.dataset.bsTheme = theme;
  toggle.setAttribute("aria-pressed", String(theme === "light"));
}

// Storage may be disabled by browser policy; the switch still works for this page.
let theme = "dark";
try {
  if (localStorage.getItem(preferenceKey) === "light") {
    theme = "light";
  }
} catch {
  // Keep the dark default when a saved preference is unavailable.
}
applyTheme(theme);
toggle.hidden = false;

toggle.addEventListener("click", () => {
  const nextTheme = root.dataset.bsTheme === "dark" ? "light" : "dark";
  applyTheme(nextTheme);
  try {
    localStorage.setItem(preferenceKey, nextTheme);
  } catch {
    // Persistence is optional; applying the theme does not require server state.
  }
});

const powerMode = document.querySelector("#power-mode");
if (powerMode) {
  function explainSelection() {
    const selected = powerMode.querySelector("input:checked");
    for (const explanation of powerMode.querySelectorAll("[data-mode]")) {
      explanation.hidden = !!selected && explanation.dataset.mode !== selected.value;
    }
  }

  powerMode.addEventListener("change", explainSelection);
  window.addEventListener("pageshow", explainSelection);
  explainSelection();
}

// Age the page-load observation without polling or fetching during local setup.
const sample = document.querySelector("[data-sample-ms]");
if (sample) {
  const expiry = Number(sample.dataset.sampleMs);
  function expire() {
    sample.textContent = "Stale player status. Refresh to check playback.";
  }
  window.setTimeout(expire, Math.max(0, expiry - performance.now()));
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) expire();
  });
}

const secondary = document.querySelector("#secondary");
if (secondary) {
  const desktop = matchMedia("(min-width: 1200px)");
  const menu = secondary.querySelector("summary");
  function adjustNavigation() {
    // Keep an active keyboard target reachable when the viewport narrows.
    secondary.open = desktop.matches || secondary.contains(document.activeElement);
    menu.hidden = desktop.matches;
  }
  desktop.addEventListener("change", adjustNavigation);
  adjustNavigation();
}

const invalid = document.querySelector(
  '.configuration [aria-invalid="true"], .configuration [role="alert"][tabindex]',
);
if (invalid) {
  invalid.focus({ preventScroll: true });
  invalid.scrollIntoView({ block: "center", behavior: "instant" });
}
