// "Price alerts" view: unusual prices on the latest day as filterable cards.
// SQL (analytics.price_alerts) decides what is unusual and computes pct_vs_mean and z_score;
// this module only counts rows for the summary strip, formats and renders.
import { getJSON, latest, STALE } from "./api.js";
import { el, formatRs, showLoading, messageCard } from "./ui.js";

const PAGE = 60;                 // cards rendered per batch
const STAGGER_MS = 10;           // delay step between cards in a batch
const STAGGER_MAX_MS = 120;      // cap, so a batch finishes animating within ~300 ms
const EMPTY_COPY = "No unusual prices on the latest day for this selection.";
const MINUS = "−";
const MONTHS = ["January", "February", "March", "April", "May", "June", "July",
  "August", "September", "October", "November", "December"];

const intIN = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
// Whole percent, ties toward zero (89.5 -> 89, -12.5 -> -12, -41.9 -> -42).
const pct0 = makeFormat({ maximumFractionDigits: 0, roundingMode: "halfTrunc" });
const z1 = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

function makeFormat(opts) {
  try {
    return new Intl.NumberFormat("en-IN", opts);
  } catch {
    const { roundingMode, ...rest } = opts;
    return new Intl.NumberFormat("en-IN", rest);
  }
}

const fetchAlerts = latest("alerts");

const isNum = (n) => n !== null && n !== undefined && n !== "" && Number.isFinite(Number(n));
const signOf = (v) => (v > 0 ? "+" : v < 0 ? MINUS : "");

function formatWholePct(n) {
  if (!isNum(n)) return "—";
  const v = Number(n);
  const body = pct0.format(Math.abs(v));
  return (body === "0" ? "" : signOf(v)) + body + "%";
}

function formatZ(n) {
  if (!isNum(n)) return null;
  const v = Number(n);
  const body = z1.format(Math.abs(v));
  return "z " + (body === "0.0" ? "" : (v < 0 ? MINUS : "")) + body;
}

function plural(n, one, many) {
  return `${intIN.format(n)} ${n === 1 ? one : many}`;
}

/** "2026-05-31" -> "31 May 2026" (by hand, so no timezone shift). */
function formatDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}` : null;
}

function filterSelect(id, label, allLabel) {
  const select = el("select", { class: "alerts-select", attrs: { id, disabled: true } },
    el("option", { text: allLabel, attrs: { value: "" } }));
  const wrap = el("label", { class: "alerts-filter", attrs: { for: id } },
    el("small", { text: label }),
    select);
  return { wrap, select };
}

function fillSelect(select, items, idKey, nameKey) {
  const sorted = [...items].sort((a, b) =>
    String(a[nameKey] ?? "").localeCompare(String(b[nameKey] ?? ""), "en", { sensitivity: "base" }));
  for (const item of sorted) {
    if (item == null || item[idKey] == null) continue;
    select.append(el("option", { text: item[nameKey] ?? "", attrs: { value: item[idKey] } }));
  }
  select.disabled = false;
}

function alertCard(row, index) {
  const crash = row.direction === "crash";
  const dir = crash ? "crash" : "spike";
  const card = el("article", {
    class: `alert-card alert-card--${dir}`,
    attrs: { style: `--delay:${Math.min(index * STAGGER_MS, STAGGER_MAX_MS)}ms` },
  },
  el("div", { class: "alert-top" },
    el("span", { class: "alert-dir", text: crash ? "▼ CRASH" : "▲ SPIKE" }),
    el("span", { class: "alert-sep", text: " · ", attrs: { "aria-hidden": "true" } }),
    el("span", { class: "alert-state", text: row.state_name ?? "" })),
  el("div", { class: "alert-pct", text: formatWholePct(row.pct_vs_mean) }),
  el("div", { class: "alert-what" },
    el("span", { class: "alert-crop", text: row.commodity_name ?? "" }),
    el("span", { class: "alert-sep", text: " · ", attrs: { "aria-hidden": "true" } }),
    el("span", { class: "alert-mandi", text: row.mandi_name ?? "" })),
  row.variety_name ? el("div", { class: "alert-variety", text: row.variety_name }) : null,
  el("div", { class: "alert-foot" },
    el("span", { class: "alert-price", text: `${formatRs(row.modal_price)} vs ${formatRs(row.mean_30d)} avg` }),
    formatZ(row.z_score) ? el("span", { class: "alert-z", text: formatZ(row.z_score) }) : null));
  return card;
}

export async function mount(container) {
  const state = filterSelect("alerts-state", "State", "All states");
  const crop = filterSelect("alerts-crop", "Crop", "All crops");

  const summary = el("p", { class: "alerts-summary", attrs: { "aria-live": "polite" } });
  const msg = el("div", { class: "alerts-msg" });
  const grid = el("div", { class: "alerts-grid" });
  const count = el("span", { class: "alerts-count" });
  const more = el("button", { class: "alerts-more-btn", text: "Show more", attrs: { type: "button" } });
  const moreBar = el("div", { class: "alerts-more", attrs: { hidden: true } }, count, more);
  const body = el("div", { class: "alerts-body" }, msg, grid, moreBar);

  container.replaceChildren(
    el("div", { class: "alerts-view" },
      el("div", { class: "alerts-head" },
        el("div", { class: "alerts-filters" }, state.wrap, crop.wrap),
        summary),
      body));

  let rows = [];
  let shown = 0;
  let dateLabel = null;

  function renderSummary() {
    if (!rows.length) { summary.replaceChildren(); return; }
    let spikes = 0, crashes = 0;
    for (const r of rows) {
      if (r.direction === "spike") spikes++;
      else if (r.direction === "crash") crashes++;
    }
    summary.replaceChildren(
      el("b", { class: "alerts-total", text: intIN.format(rows.length) }),
      ` ${rows.length === 1 ? "unusual price" : "unusual prices"}${dateLabel ? ` on ${dateLabel}` : ""}`,
      el("span", { class: "alerts-dot", text: " · ", attrs: { "aria-hidden": "true" } }),
      el("span", { class: "alerts-n-spike", text: plural(spikes, "spike", "spikes") }),
      el("span", { class: "alerts-dot", text: " · ", attrs: { "aria-hidden": "true" } }),
      el("span", { class: "alerts-n-crash", text: plural(crashes, "crash", "crashes") }));
  }

  function renderMore() {
    const left = rows.length - shown;
    moreBar.hidden = left <= 0;
    count.textContent = `Showing ${intIN.format(shown)} of ${intIN.format(rows.length)}`;
  }

  function showNext() {
    const batch = rows.slice(shown, shown + PAGE);
    const frag = document.createDocumentFragment();
    batch.forEach((r, i) => frag.append(alertCard(r, i)));
    grid.append(frag);
    shown += batch.length;
    renderMore();
  }

  function render(data) {
    rows = data;
    shown = 0;
    grid.replaceChildren();
    msg.replaceChildren();
    renderSummary();
    if (!rows.length) {
      moreBar.hidden = true;
      messageCard(msg, EMPTY_COPY);
      return;
    }
    showNext();
  }

  function showError(err) {
    rows = [];
    shown = 0;
    grid.replaceChildren();
    moreBar.hidden = true;
    summary.replaceChildren();
    const text = (err && err.message) || "Could not load price alerts.";
    messageCard(msg, `Could not load price alerts. ${text}`.trim(), {
      tone: "warn",
      action: { label: "Try again", onClick: () => load() },
    });
  }

  async function load() {
    const done = showLoading(body);
    const params = {
      state_id: state.select.value || null,
      commodity_id: crop.select.value || null,
    };
    try {
      const data = await fetchAlerts("/api/alerts", params);
      if (data === STALE) return;
      if (!Array.isArray(data)) throw new Error("The server sent an unreadable answer.");
      render(data);
    } catch (err) {
      showError(err);
    } finally {
      done();
    }
  }

  more.addEventListener("click", showNext);
  state.select.addEventListener("change", () => load());
  crop.select.addEventListener("change", () => load());

  // Filter lists and the as-of date load alongside the first (slow, then cached) alerts call.
  const lists = Promise.all([
    getJSON("/api/states").then((d) => { if (Array.isArray(d)) fillSelect(state.select, d, "state_id", "state_name"); }),
    getJSON("/api/commodities").then((d) => { if (Array.isArray(d)) fillSelect(crop.select, d, "commodity_id", "commodity_name"); }),
    getJSON("/api/meta").then((m) => {
      dateLabel = formatDate(m && m.as_of);
      renderSummary();
    }),
  ]).catch((err) => {
    console.warn("Price alerts: filter lists could not load", err);
  });

  await Promise.all([load(), lists]);
}
