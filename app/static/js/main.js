// Shell: theme, tab routing (#sell | #alerts | #trends), as-of date, lazy view modules.
import { initTheme } from "./theme.js";
import { getJSON } from "./api.js";
import { el, messageCard } from "./ui.js";

const TABS = ["sell", "alerts", "trends"];
const DEFAULT_TAB = "sell";
const MODULES = {
  sell: () => import("./sell.js"),
  alerts: () => import("./alerts.js"),
  trends: () => import("./trends.js"),
};
const MONTHS = ["January", "February", "March", "April", "May", "June", "July",
  "August", "September", "October", "November", "December"];

const mounted = new Set();

function tabFromHash() {
  const name = location.hash.replace(/^#/, "");
  return TABS.includes(name) ? name : null;
}

async function mountView(name, container) {
  if (mounted.has(name)) return;
  mounted.add(name);
  try {
    const mod = await MODULES[name]();
    await mod.mount(container);
  } catch (err) {
    // A module that fails to import and one that fails to start get the same warning card.
    console.error(`Could not start the ${name} view`, err);
    messageCard(container, "This view could not load. Reload the page to try again.", { tone: "warn" });
  }
}

function activate(name) {
  for (const tab of document.querySelectorAll(".tab[data-tab]")) {
    const on = tab.dataset.tab === name;
    tab.setAttribute("aria-selected", String(on));
    tab.tabIndex = on ? 0 : -1;
  }
  for (const t of TABS) {
    const view = document.getElementById(`view-${t}`);
    if (view) view.hidden = t !== name;
  }
  mountView(name, document.getElementById(`view-${name}`));
}

function route() {
  const name = tabFromHash();
  if (!name) {
    history.replaceState(null, "", `#${DEFAULT_TAB}`);
    activate(DEFAULT_TAB);
  } else {
    activate(name);
  }
}

function wireTabs() {
  const tabs = [...document.querySelectorAll(".tab[data-tab]")];
  for (const tab of tabs) {
    tab.addEventListener("click", () => {
      if (tabFromHash() === tab.dataset.tab) return;
      location.hash = tab.dataset.tab;
    });
    // Arrow keys move between tabs (WAI-ARIA tabs pattern).
    tab.addEventListener("keydown", (e) => {
      const i = tabs.indexOf(tab);
      let next = null;
      if (e.key === "ArrowRight") next = tabs[(i + 1) % tabs.length];
      else if (e.key === "ArrowLeft") next = tabs[(i - 1 + tabs.length) % tabs.length];
      else if (e.key === "Home") next = tabs[0];
      else if (e.key === "End") next = tabs[tabs.length - 1];
      if (!next) return;
      e.preventDefault();
      location.hash = next.dataset.tab;
      next.focus();
    });
  }
  window.addEventListener("hashchange", route);
}

/** "2026-05-31" -> "31 May 2026" (parsed by hand, so no timezone shift). */
function formatDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
  if (!m) return null;
  return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}`;
}

async function showAsOf() {
  const slot = document.getElementById("as-of");
  if (!slot) return;
  try {
    const meta = await getJSON("/api/meta");
    const date = formatDate(meta && meta.as_of);
    if (date) slot.replaceChildren("Prices as of ", el("b", { text: date }));
  } catch {
    slot.replaceChildren(); // no date rather than a wrong one
  }
}

initTheme();
wireTabs();
route();
showAsOf();
