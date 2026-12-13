// "Where to sell" view: controls (crop, market, radius, variety, transport cost), the map and the
// ranked results. Every figure shown comes from a SQL column; this file only fetches, formats and
// renders. Data is inserted with textContent only (market names contain "(", "&", trailing spaces).
import { getJSON, latest, STALE } from "./api.js";
import { el, formatRs, formatKm, formatSigned, messageCard, showLoading } from "./ui.js";
import { createMap } from "./map.js";

const RADIUS = { min: 25, max: 300, step: 5, initial: 100 };
const COST = { min: 0, max: 10, step: 0.25, initial: 0 };
const ANIM_MS = 400;

const NO_BASELINE = "No recent price at your home market or in its district, so gains cannot be computed; markets are ranked by price.";
const NOTHING_300 = "Nothing reported within 300 km in the last 7 days. Try another market or crop.";

// One latest() wrapper per kind of load: a newer call supersedes an older one of the same kind.
const fetchMarkets = latest("sell-markets");
const fetchHome = latest("sell-home");
const fetchVarieties = latest("sell-varieties");
const fetchWider = latest("sell-wider");
const fetchResults = latest("sell-results");

const reduceMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const isNum = (v) => v !== null && v !== undefined && v !== "" && Number.isFinite(Number(v));

function need(data) {
  // getJSON resolves to null when a 2xx body could not be read: treat that as a failure.
  if (data === null || data === undefined) throw new Error("The server sent an empty reply.");
  return data;
}

function rupeesSigned(n) {
  const v = Math.round(Number(n));
  return (v > 0 ? "+" : v < 0 ? "−" : "") + formatRs(Math.abs(v));
}

function costLabel(v) {
  const n = Number(v);
  const s = Number.isInteger(n) ? String(n) : n.toFixed(2).replace(/0$/, "");
  return `₹${s} / quintal / km`;
}

function pctPhrase(p) {
  if (!isNum(p)) return null;
  const v = Number(p);
  return `${Math.abs(v).toFixed(1)}% ${v < 0 ? "below" : "above"} its 30-day average`;
}

/** Count text up from `from` to `to` over ~400 ms; the final frame shows format(to) exactly. */
function animateText(node, from, to, format) {
  if (node._anim) cancelAnimationFrame(node._anim);
  if (!isNum(to) || !isNum(from) || reduceMotion() || Number(from) === Number(to)) {
    node.textContent = format(to);
    return;
  }
  const a = Number(from);
  const b = Number(to);
  const t0 = performance.now();
  const step = (now) => {
    const k = Math.min(1, (now - t0) / ANIM_MS);
    const e = 1 - Math.pow(1 - k, 3);
    node.textContent = k < 1 ? format(a + (b - a) * e) : format(b);
    if (k < 1) node._anim = requestAnimationFrame(step);
    else node._anim = 0;
  };
  node._anim = requestAnimationFrame(step);
}

function field(label, control, { cls = "", value = null } = {}) {
  return el("label", { class: `sell-field ${cls}`.trim() },
    el("span", { class: "sell-field-head" },
      label instanceof Node ? label : el("span", { class: "sell-field-label", text: label }),
      value),
    control);
}

export async function mount(container) {
  // ---------- state ----------
  const st = {
    commodityId: null,
    marketId: null,
    marketLabel: "",
    markets: [],          // [{mandi_id, label}]
    varietyId: null,
    varieties: [],        // [{variety_id, variety_name, markets}]
    radius: RADIUS.initial,
    cost: COST.initial,
    rows: [],
    selected: null,
    shownGain: null,      // last hero amount shown, for the count-up
    shownRow: new Map(),  // mandi_id -> {price, gain} last shown
  };
  let gen = 0; // bumps on every refresh; an older refresh stops at its next await
  // Deepest level a superseded refresh still owed (e.g. a cost change during a radius load must
  // still reload the varieties for the new radius).
  const LEVELS = ["results", "radius", "market", "crop"];
  let owed = null;

  // ---------- controls ----------
  const cropSel = el("select", { class: "sell-input", attrs: { id: "sell-crop", "aria-label": "Crop" } });

  const marketList = el("datalist", { attrs: { id: "sell-market-list" } });
  const marketInput = el("input", {
    class: "sell-input sell-market",
    attrs: { id: "sell-market", type: "text", list: "sell-market-list", autocomplete: "off",
      spellcheck: "false", placeholder: "Type to search markets", "aria-label": "Your market" },
  });

  const radiusOut = el("output", { class: "sell-field-value", text: `${RADIUS.initial} km`, attrs: { for: "sell-radius" } });
  const radiusInput = el("input", {
    class: "sell-range",
    attrs: { id: "sell-radius", type: "range", min: RADIUS.min, max: RADIUS.max, step: RADIUS.step,
      value: RADIUS.initial, "aria-label": "Radius in kilometres" },
  });

  const varietyLabel = el("span", { class: "sell-field-label", text: `Variety (within ${RADIUS.initial} km)` });
  const varietySel = el("select", { class: "sell-input", attrs: { id: "sell-variety", "aria-label": "Variety" } });

  const costOut = el("output", { class: "sell-field-value", text: costLabel(COST.initial), attrs: { for: "sell-cost" } });
  const costInput = el("input", {
    class: "sell-range",
    attrs: { id: "sell-cost", type: "range", min: COST.min, max: COST.max, step: COST.step,
      value: COST.initial, "aria-label": "Transport cost in rupees per quintal per km" },
  });

  const controls = el("div", { class: "sell-controls" },
    field("Crop", cropSel, { cls: "f-crop" }),
    field("Your market", el("span", { class: "sell-market-wrap" }, marketInput, marketList), { cls: "f-market" }),
    field("Radius", radiusInput, { cls: "f-radius", value: radiusOut }),
    field(varietyLabel, varietySel, { cls: "f-variety" }),
    field("Transport cost", costInput, { cls: "f-cost", value: costOut }));

  const note = el("p", { class: "sell-note", attrs: { role: "status", hidden: true } });

  // ---------- results area ----------
  const mapPanel = el("div", { class: "panel sell-map-panel" });
  const headRadius = el("b", { class: "results-radius", text: `${RADIUS.initial} km` });
  const headMeta = el("span", { class: "results-meta" });
  const head = el("div", { class: "results-head", attrs: { "aria-live": "polite" } },
    el("span", { class: "results-within" }, "Within ", headRadius), headMeta);
  const heroSlot = el("div", { class: "sell-hero-slot" });
  const listSlot = el("div", { class: "panel ruled sell-list", attrs: { hidden: true } });
  const side = el("div", { class: "sell-side" }, head, heroSlot, listSlot);
  const grid = el("div", { class: "sell-grid" }, mapPanel, side);

  container.replaceChildren(el("div", { class: "sell" }, controls, note, grid));

  const map = createMap(mapPanel);
  map.onSelect((id) => select(id, { from: "map" }));
  window.addEventListener("themechange", () => map.retheme());

  // ---------- helpers ----------
  function setRangeFill(input) {
    const min = Number(input.min), max = Number(input.max), v = Number(input.value);
    input.style.setProperty("--fill", `${((v - min) / (max - min)) * 100}%`);
  }
  setRangeFill(radiusInput);
  setRangeFill(costInput);

  function showNote(text) {
    note.textContent = text || "";
    note.hidden = !text;
  }

  function setHead(radius, meta) {
    headRadius.textContent = `${radius} km`;
    headMeta.textContent = meta ? ` · ${meta}` : "";
  }

  function clearResults() {
    st.rows = [];
    st.selected = null;
    listSlot.replaceChildren();
    listSlot.hidden = true;
    map.setMarkets([]);
  }

  function warn(err) {
    clearResults();
    messageCard(heroSlot, (err && err.message) || "Something went wrong. Try again.", { tone: "warn" });
  }

  function fillMarkets(list) {
    st.markets = list;
    const opts = list.map((m) => {
      const o = document.createElement("option");
      o.value = m.label; // property assignment: never parsed as HTML
      return o;
    });
    marketList.replaceChildren(...opts);
  }

  function setMarket(m) {
    st.marketId = m ? Number(m.mandi_id) : null;
    st.marketLabel = m ? m.label : "";
    marketInput.value = st.marketLabel;
    marketInput.title = st.marketLabel;
  }

  function fillVarieties(list) {
    st.varieties = list;
    if (!list.length) {
      varietySel.replaceChildren(el("option", { text: "None reported", attrs: { value: "" } }));
      varietySel.disabled = true;
      return;
    }
    varietySel.disabled = false;
    varietySel.replaceChildren(...list.map((v) => el("option", {
      text: `${v.variety_name} · ${v.markets} ${Number(v.markets) === 1 ? "market" : "markets"}`,
      attrs: { value: v.variety_id },
    })));
  }

  // ---------- the load pipeline ----------
  // level: "crop" (markets → home → varieties → results), "market"/"radius" (varieties → results),
  // "results" (variety or cost change). Each step checks it is still the newest refresh.
  async function refresh(requested) {
    const level = owed && LEVELS.indexOf(owed) > LEVELS.indexOf(requested) ? owed : requested;
    owed = level;
    const my = ++gen;
    const stale = (d) => d === STALE || my !== gen;
    const done = showLoading(side);
    try {
      if (level === "crop") {
        const list = await fetchMarkets("/api/markets", { commodity_id: st.commodityId });
        if (stale(list)) return;
        fillMarkets(need(list));
        const keep = st.markets.find((m) => Number(m.mandi_id) === st.marketId);
        setMarket(keep || st.markets[0] || null);
        if (st.marketId === null) {
          clearResults();
          setHead(st.radius, null);
          messageCard(heroSlot, "No markets with a location are listed for this crop. Try another crop.");
          return;
        }
      }

      if (level === "crop" || level === "market") {
        const home = await fetchHome(`/api/markets/${st.marketId}`);
        if (stale(home)) return;
        need(home);
        if (isNum(home.longitude) && isNum(home.latitude)) {
          map.setHome([Number(home.longitude), Number(home.latitude)], home.label);
        } else {
          map.setHome(null);
        }
      }

      if (level === "crop" || level === "market" || level === "radius") {
        const radius = st.radius;
        map.setRadius(radius);
        const list = await fetchVarieties("/api/varieties-near",
          { commodity_id: st.commodityId, mandi_id: st.marketId, radius_km: radius });
        if (stale(list)) return;
        const prev = st.varieties.find((v) => Number(v.variety_id) === st.varietyId) || null;
        fillVarieties(need(list));
        varietyLabel.textContent = `Variety (within ${radius} km)`;
        showNote("");

        if (!st.varieties.length) {
          st.varietyId = null;
          clearResults();
          setHead(radius, "nothing reported in the last 7 days");
          const wider = await fetchWider("/api/wider-radius", { commodity_id: st.commodityId, mandi_id: st.marketId });
          if (stale(wider)) return;
          const next = need(wider).radius_km;
          if (isNum(next)) {
            messageCard(heroSlot, `Nothing reported within ${radius} km in the last 7 days.`, {
              action: { label: `Try ${next} km`, onClick: () => setRadius(Number(next)) },
            });
          } else {
            messageCard(heroSlot, NOTHING_300);
          }
          return;
        }

        const still = st.varieties.find((v) => Number(v.variety_id) === st.varietyId);
        if (!still) {
          const first = st.varieties[0];
          if (prev && level !== "crop") {
            showNote(`${prev.variety_name} is not reported within ${radius} km; showing ${first.variety_name}.`);
          }
          st.varietyId = Number(first.variety_id);
        }
        varietySel.value = String(st.varietyId);
      }

      if (st.varietyId === null) return; // nothing to rank (empty-varieties card is showing)

      const params = { commodity_id: st.commodityId, variety_id: st.varietyId, mandi_id: st.marketId,
        radius_km: st.radius, cost: st.cost };
      const rows = await fetchResults("/api/where-to-sell", params);
      if (stale(rows)) return;
      renderResults(need(rows), params.radius_km);
    } catch (err) {
      if (my !== gen) return;
      if (err && err.name === "AbortError") return;
      warn(err);
    } finally {
      if (my === gen) owed = null; // finished (or failed) as the newest: nothing left owed
      done();
    }
  }

  // ---------- results rendering ----------
  function renderResults(rows, radius) {
    st.rows = rows;
    const variety = st.varieties.find((v) => Number(v.variety_id) === st.varietyId);
    const vname = variety ? variety.variety_name : "";
    setHead(radius, rows.length
      ? `${vname} · ${rows.length} ${rows.length === 1 ? "market" : "markets"}`
      : `${vname} · no reports`);

    map.setMarkets(rows);
    if (!rows.length) {
      clearResults();
      messageCard(heroSlot, `No ${vname} prices reported within ${radius} km in the last 7 days.`);
      return;
    }

    renderHero(rows[0], radius);
    renderList(rows);
    if (st.selected !== null && !rows.some((r) => Number(r.mandi_id) === st.selected)) st.selected = null;
    map.highlight(st.selected);
  }

  function baselineLine(top) {
    const parts = [];
    if (top.baseline_source === "district_median") {
      parts.push(`vs ${formatRs(top.baseline_price)} (median in your district; your market has no recent price)`);
    } else {
      parts.push(`vs ${formatRs(top.baseline_price)} at your market`);
    }
    const pct = pctPhrase(top.vs_30d_avg_pct);
    if (pct) parts.push(pct);
    return parts.join(" · ");
  }

  function renderHero(top, radius) {
    if (top.baseline_source === null || top.baseline_source === undefined) {
      st.shownGain = null;
      messageCard(heroSlot, NO_BASELINE);
      return;
    }
    const gain = Number(top.net_gain);
    if (isNum(top.net_gain) && gain > 0) {
      const amt = el("span", { class: "hero-amt-num" });
      const hero = el("div", { class: "hero hero-best" },
        el("div", { class: "hero-stamp", text: "BEST PRICE", attrs: { "aria-hidden": "true" } }),
        el("div", { class: "hero-kicker" },
          el("span", { text: "Sell at " }),
          el("span", { class: "hero-name", text: top.mandi_name }),
          el("span", { text: ` · ${formatKm(top.distance_km)}` })),
        el("div", { class: "hero-amt" }, amt, el("span", { class: "hero-unit", text: " / quintal" })),
        el("div", { class: "hero-line", text: baselineLine(top) }));
      heroSlot.replaceChildren(hero);
      animateText(amt, st.shownGain ?? 0, gain, rupeesSigned);
      st.shownGain = gain;
    } else {
      st.shownGain = null;
      const hero = el("div", { class: "hero hero-home" },
        el("div", { class: "hero-kicker", text: "Your market" }),
        el("div", { class: "hero-msg", text: `Your home market is already the best option within ${radius} km.` }),
        el("div", { class: "hero-line", text: top.baseline_source === "district_median"
          ? `Baseline: ${formatRs(top.baseline_price)} (median in your district; your market has no recent price)`
          : `Baseline: ${formatRs(top.baseline_price)} at your market` }));
      heroSlot.replaceChildren(hero);
    }
  }

  function renderList(rows) {
    const head = el("div", { class: "sell-row sell-row-head", attrs: { "aria-hidden": "true" } },
      el("span", { text: "#" }), el("span", { text: "Market" }), el("span", { class: "num", text: "Distance" }),
      el("span", { class: "num", text: "Price" }), el("span", { class: "num", text: "Net gain" }));

    const items = rows.map((r) => {
      const id = Number(r.mandi_id);
      const g = isNum(r.net_gain) ? Number(r.net_gain) : null;
      const price = el("span", { class: "num c-price" });
      const gain = el("span", { class: `num c-gain ${g === null ? "" : g > 0 ? "is-good" : g < 0 ? "is-bad" : ""}`.trim() });
      const item = el("li", {
        class: "sell-row",
        attrs: { "data-id": id, tabindex: 0, role: "button", "aria-pressed": String(st.selected === id) },
        on: {
          click: () => select(id, { from: "list" }),
          keydown: (e) => {
            if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(id, { from: "list" }); }
          },
        },
      },
      el("span", { class: "c-rank", text: r.rank }),
      el("span", { class: "c-name" },
        el("span", { class: "c-mandi", text: r.mandi_name }),
        el("small", { class: "c-district", text: r.district_name })),
      el("span", { class: "num c-dist", text: formatKm(r.distance_km) }),
      price, gain);

      const before = st.shownRow.get(id);
      animateText(price, before ? before.price : null, r.modal_price, formatRs);
      if (g === null) gain.textContent = "—";
      else animateText(gain, before && isNum(before.gain) ? before.gain : 0, g, formatSigned);
      return item;
    });

    st.shownRow = new Map(rows.map((r) => [Number(r.mandi_id), { price: r.modal_price, gain: r.net_gain }]));
    listSlot.replaceChildren(head, el("ol", { class: "sell-rows" }, ...items));
    listSlot.hidden = false;
    markSelected();
  }

  function markSelected() {
    for (const li of listSlot.querySelectorAll(".sell-row[data-id]")) {
      const on = Number(li.dataset.id) === st.selected;
      li.classList.toggle("is-selected", on);
      li.setAttribute("aria-pressed", String(on));
    }
  }

  function select(id, { from }) {
    st.selected = st.selected === id && from === "list" ? null : id;
    markSelected();
    if (from === "list") map.highlight(st.selected);
    if (from === "map" && st.selected !== null) {
      const li = listSlot.querySelector(`.sell-row[data-id="${st.selected}"]`);
      if (li) li.scrollIntoView({ block: "nearest", behavior: reduceMotion() ? "auto" : "smooth" });
    }
  }

  function setRadius(km) {
    radiusInput.value = String(km);
    st.radius = Number(radiusInput.value);
    radiusOut.textContent = `${st.radius} km`;
    setRangeFill(radiusInput);
    refresh("radius");
  }

  // ---------- events ----------
  cropSel.addEventListener("change", () => {
    st.commodityId = Number(cropSel.value);
    st.varietyId = null;
    st.varieties = [];
    showNote("");
    refresh("crop");
  });

  marketInput.addEventListener("focus", () => marketInput.select());
  marketInput.addEventListener("change", () => {
    const typed = marketInput.value;
    const m = st.markets.find((x) => x.label === typed)
      || st.markets.find((x) => x.label.trim().toLowerCase() === typed.trim().toLowerCase());
    if (!m) { marketInput.value = st.marketLabel; return; }
    if (Number(m.mandi_id) === st.marketId) { marketInput.value = st.marketLabel; return; }
    setMarket(m);
    refresh("market");
  });
  marketInput.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { marketInput.value = st.marketLabel; marketInput.blur(); }
  });

  radiusInput.addEventListener("input", () => {
    radiusOut.textContent = `${radiusInput.value} km`;
    setRangeFill(radiusInput);
  });
  radiusInput.addEventListener("change", () => setRadius(Number(radiusInput.value)));

  varietySel.addEventListener("change", () => {
    if (!varietySel.value) return;
    st.varietyId = Number(varietySel.value);
    showNote("");
    refresh("results");
  });

  costInput.addEventListener("input", () => {
    costOut.textContent = costLabel(costInput.value);
    setRangeFill(costInput);
  });
  costInput.addEventListener("change", () => {
    st.cost = Number(costInput.value);
    refresh("results");
  });

  // ---------- first load ----------
  const done = showLoading(side);
  let crops;
  try {
    crops = need(await getJSON("/api/commodities"));
  } catch (err) {
    setHead(st.radius, null);
    messageCard(heroSlot, (err && err.message) || "Could not load the crop list.", { tone: "warn" });
    return;
  } finally {
    done();
  }
  if (!crops.length) {
    messageCard(heroSlot, "No crops are available in the database yet.");
    return;
  }
  cropSel.replaceChildren(...crops.map((c) => el("option", { text: c.commodity_name, attrs: { value: c.commodity_id } })));
  st.commodityId = Number(crops[0].commodity_id);
  cropSel.value = String(st.commodityId);
  await refresh("crop");
}
