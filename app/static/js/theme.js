// Light (ledger) / dark (soil) theme.
// First visit follows the OS preference; an explicit choice is kept in localStorage["mandi-theme"].
// Every switch dispatches window "themechange" with detail.theme so maps and charts can re-colour.

const KEY = "mandi-theme";
const META_COLOURS = { light: "#7b1e22", dark: "#1f150e" };
const root = document.documentElement;
let started = false;

function storedTheme() {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "dark" ? v : null;
  } catch {
    return null;
  }
}

function osTheme() {
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function currentTheme() {
  return root.dataset.theme === "dark" ? "dark" : "light";
}

function paint(theme) {
  root.dataset.theme = theme;
  const toggle = document.getElementById("theme-toggle");
  if (toggle) toggle.setAttribute("aria-checked", String(theme === "dark"));
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", META_COLOURS[theme]);
}

function switchTo(theme, { persist }) {
  if (persist) {
    try { localStorage.setItem(KEY, theme); } catch { /* private mode: theme still applies */ }
  }
  if (theme === currentTheme()) return;
  paint(theme);
  window.dispatchEvent(new CustomEvent("themechange", { detail: { theme } }));
}

export function initTheme() {
  if (started) return currentTheme();
  started = true;

  paint(storedTheme() ?? osTheme());

  const toggle = document.getElementById("theme-toggle");
  if (toggle) {
    toggle.addEventListener("click", () => {
      switchTo(currentTheme() === "dark" ? "light" : "dark", { persist: true });
    });
  }

  // Follow OS changes until the user picks a theme themselves.
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => {
    if (!storedTheme()) switchTo(e.matches ? "dark" : "light", { persist: false });
  });

  // Turn colour transitions on only after the first frame, so the initial paint never animates.
  requestAnimationFrame(() => requestAnimationFrame(() => root.classList.add("theme-ready")));

  return currentTheme();
}
