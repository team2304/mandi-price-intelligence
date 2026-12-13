// DOM and formatting helpers. Text is only ever set through textContent / text nodes,
// so data such as "Kilo(F&V) Apmc" always displays literally.

/**
 * el("div", { class: "row", text: "Onion", attrs: { "data-id": 3 }, on: { click: fn } }, ...children)
 * Children may be Nodes or strings (added as text nodes); null, undefined and false are skipped.
 */
export function el(tag, opts = {}, ...children) {
  const node = document.createElement(tag);
  const { class: cls, text, attrs, on } = opts || {};
  if (cls) node.className = cls;
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      node.setAttribute(k, v === true ? "" : String(v));
    }
  }
  if (on) {
    for (const [type, fn] of Object.entries(on)) node.addEventListener(type, fn);
  }
  if (text !== undefined && text !== null) node.textContent = String(text);
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

const MINUS = "−";
const intIN = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const pct1 = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const DASH = "—";

const isNum = (n) => n !== null && n !== undefined && n !== "" && Number.isFinite(Number(n));

/** 1470 -> "₹1,470" (en-IN grouping, no decimals); negative -> "−₹100". */
export function formatRs(n) {
  if (!isNum(n)) return DASH;
  const v = Math.round(Number(n));
  return (v < 0 ? MINUS : "") + "₹" + intIN.format(Math.abs(v));
}

/** 370 -> "+370", -100 -> "−100" (true minus sign), 0 -> "0". */
export function formatSigned(n) {
  if (!isNum(n)) return DASH;
  const v = Math.round(Number(n));
  return (v > 0 ? "+" : v < 0 ? MINUS : "") + intIN.format(Math.abs(v));
}

/** 5.2 -> "+5.2%", -11.96 -> "−12.0%". The input is already a percentage. */
export function formatPct(n) {
  if (!isNum(n)) return DASH;
  const v = Math.round(Number(n) * 10) / 10;
  return (v > 0 ? "+" : v < 0 ? MINUS : "") + pct1.format(Math.abs(v)) + "%";
}

/** 37.4 -> "37 km". */
export function formatKm(n) {
  if (!isNum(n)) return DASH;
  return intIN.format(Math.round(Number(n))) + " km";
}

/** Value of a theme custom property, e.g. cssVar("--accent") -> "#7b1e22". */
export function cssVar(name) {
  const prop = name.startsWith("--") ? name : `--${name}`;
  return getComputedStyle(document.documentElement).getPropertyValue(prop).trim();
}

/**
 * Show a loading overlay over container, but only if the work takes longer than 300 ms.
 * Returns done(), which cancels the timer or removes the overlay.
 */
export function showLoading(container, { delay = 300 } = {}) {
  let overlay = null;
  const timer = setTimeout(() => {
    overlay = el("div", { class: "loading", attrs: { role: "status" } },
      el("span", { class: "loading-dots", attrs: { "aria-hidden": "true" } }, el("i"), el("i"), el("i")),
      el("span", { class: "visually-hidden", text: "Loading" }));
    container.classList.add("is-loading");
    container.append(overlay);
  }, delay);

  return function done() {
    clearTimeout(timer);
    if (overlay) overlay.remove();
    overlay = null;
    if (!container.querySelector(":scope > .loading")) container.classList.remove("is-loading");
  };
}

/**
 * Replace container's content with a message card.
 * tone: "info" | "warn"; action: optional { label, onClick } rendered as a button.
 * Returns the card element.
 */
export function messageCard(container, text, { tone = "info", action } = {}) {
  const t = tone === "warn" ? "warn" : "info";
  const card = el("div", { class: `message-card tone-${t}`, attrs: { role: t === "warn" ? "alert" : "status" } },
    el("span", { class: "message-mark", text: t === "warn" ? "!" : "i", attrs: { "aria-hidden": "true" } }),
    el("div", { class: "message-body" },
      el("p", { class: "message-text", text }),
      action ? el("button", {
        class: "message-action",
        text: action.label,
        attrs: { type: "button" },
        on: { click: action.onClick },
      }) : null));
  container.replaceChildren(card);
  return card;
}
