// Trends view: national monthly price vs previous year, best months to sell, state ranking.
// All numbers come straight from the SQL functions behind /api/trends/*; this file only formats
// and draws them. Names are always set with textContent (via el()).
import { getJSON, latest, STALE } from "./api.js";
import { el, formatRs, cssVar, showLoading, messageCard } from "./ui.js";
import { currentTheme } from "./theme.js";

const MSG_NO_HISTORY = "No price history for this crop and variety.";
const MSG_NO_RANGE = "No prices in this date range.";

const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTH = ["January", "February", "March", "April", "May", "June", "July",
  "August", "September", "October", "November", "December"];
const INITIAL_WINDOW = 12; // months visible in the line chart before zooming out

const loadVarieties = latest("trends-varieties");
const loadYoy = latest("trends-yoy");
const loadSeason = latest("trends-season");
const loadRanking = latest("trends-ranking");

/** "2026-05-01" -> { y: 2026, m: 5 } (by hand, so no timezone shift). */
function ym(iso) {
  const m = /^(\d{4})-(\d{2})/.exec(iso || "");
  return m ? { y: Number(m[1]), m: Number(m[2]) } : null;
}
const shortMonth = (iso) => { const d = ym(iso); return d ? `${MON[d.m - 1]} ${String(d.y).slice(2)}` : String(iso); };
const longMonth = (iso) => { const d = ym(iso); return d ? `${MONTH[d.m - 1]} ${d.y}` : String(iso); };
const prevYearMonth = (iso) => { const d = ym(iso); return d ? `${MONTH[d.m - 1]} ${d.y - 1}` : "Previous year"; };
const num = (v) => (v === null || v === undefined || v === "" ? null : Number(v));

function palette() {
  const dark = currentTheme() === "dark";
  return {
    accent: cssVar("--accent"),
    ink: cssVar("--ink"),
    muted: cssVar("--muted"),
    line: cssVar("--line"),
    rule: dark ? "rgba(244, 234, 217, .08)" : cssVar("--rule"),
    surface: dark ? "#2c2017" : cssVar("--card"),
    font: cssVar("--font-ui") || "sans-serif",
    display: cssVar("--font-display") || "serif",
  };
}

/** The accent colour at a given alpha, for area fills and faded bars. */
function alpha(colour, a) {
  const hex = /^#([0-9a-f]{6})$/i.exec(colour);
  if (!hex) return colour;
  const n = parseInt(hex[1], 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}

function tooltipBase(p) {
  return {
    backgroundColor: p.surface,
    borderColor: p.line,
    borderWidth: 1,
    padding: [8, 12],
    textStyle: { color: p.ink, fontFamily: p.font, fontSize: 13 },
    extraCssText: "border-radius:10px;box-shadow:0 10px 24px -10px rgba(0,0,0,.35);",
  };
}

/** One "label  ₹value" row in a tooltip, built from DOM nodes. */
function tipRow(colour, label, value, dashed) {
  return el("div", { class: "tr-tip-row" },
    el("span", { class: dashed ? "tr-tip-key is-dashed" : "tr-tip-key", attrs: { style: `--key:${colour}` } }),
    el("span", { class: "tr-tip-label", text: label }),
    el("b", { class: "tr-tip-value", text: value }));
}

/** Bring up an ECharts instance and keep it sized to its host (hidden at init, window resizes). */
function makeChart(host) {
  const chart = echarts.init(host, null, { renderer: "canvas" });
  const ro = new ResizeObserver(() => {
    if (host.clientWidth && host.clientHeight) chart.resize();
  });
  ro.observe(host);
  window.addEventListener("resize", () => chart.resize());
  return chart;
}

function panel(title, extraClass, ...headExtras) {
  const head = el("div", { class: "tr-panel-head" }, el("h4", { class: "tr-title", text: title }), ...headExtras);
  const body = el("div", { class: "tr-body" });
  const msg = el("div", { class: "tr-msg", attrs: { hidden: true } });
  const node = el("section", { class: `panel tr-panel ${extraClass}` }, head, body, msg);
  return { node, body, msg };
}

/** Show either the panel's content or a message card in its dedicated slot. */
function showMessage(p, text, tone) {
  p.body.hidden = true;
  p.msg.hidden = false;
  messageCard(p.msg, text, { tone });
}
function showBody(p) {
  p.msg.hidden = true;
  p.msg.replaceChildren();
  p.body.hidden = false;
}
const errorText = (err) => (err && err.message) || "Could not load this panel.";

export async function mount(container) {
  // ---------- skeleton ----------
  const cropSel = el("select", { class: "tr-select", attrs: { id: "tr-crop", "aria-label": "Crop" } });
  const varSel = el("select", { class: "tr-select", attrs: { id: "tr-variety", "aria-label": "Variety" } });
  const field = (label, control, forId) =>
    el("label", { class: "tr-field", attrs: { for: forId } }, el("small", { text: label }), control);

  const subtitle = el("span", { class: "tr-sub" });
  const controls = el("div", { class: "tr-controls" },
    field("Crop", cropSel, "tr-crop"), field("Variety", varSel, "tr-variety"));
  const sec = el("div", { class: "tr-sec" }, el("span", { text: "Trends" }), subtitle);

  const yoyLegend = el("div", { class: "tr-legend", attrs: { "aria-hidden": "true" } },
    el("span", { class: "tr-legend-item" }, el("i", { class: "tr-swatch" }), "This year"),
    el("span", { class: "tr-legend-item" }, el("i", { class: "tr-swatch is-dashed" }), "Previous year"));
  const peakLabel = el("span", { class: "tr-peak" });

  const pYoy = panel("Monthly price vs previous year", "tr-yoy", yoyLegend);
  const pSeason = panel("Best months to sell", "tr-season", peakLabel);

  const fromIn = el("input", { class: "tr-date", attrs: { type: "date", id: "tr-from" } });
  const toIn = el("input", { class: "tr-date", attrs: { type: "date", id: "tr-to" } });
  const dateFields = el("div", { class: "tr-dates" },
    field("From", fromIn, "tr-from"), field("To", toIn, "tr-to"));
  const pRank = panel("State ranking", "tr-rank", dateFields);

  const yoyHost = el("div", { class: "tr-chart tr-chart-yoy" });
  const seasonHost = el("div", { class: "tr-chart tr-chart-season" });
  pYoy.body.append(yoyHost);
  pSeason.body.append(seasonHost);

  const rankTable = el("table", { class: "tr-table" },
    el("thead", {}, el("tr", {},
      el("th", { class: "tr-col-rank", text: "Rank", attrs: { scope: "col" } }),
      el("th", { text: "State", attrs: { scope: "col" } }),
      el("th", { class: "tr-col-price", text: "Price / quintal", attrs: { scope: "col" } }))),
    el("tbody"));
  pRank.body.append(el("div", { class: "tr-table-wrap ruled" }, rankTable));

  const top = el("div", { class: "tr-grid" }, pYoy.node, pSeason.node);
  const pageMsg = el("div", { class: "tr-page-msg", attrs: { hidden: true } });
  container.replaceChildren(el("div", { class: "trends" }, controls, sec, pageMsg, top, pRank.node));

  const yoyChart = makeChart(yoyHost);
  const seasonChart = makeChart(seasonHost);

  // State shared by the loaders. `sel` identifies the crop+variety a response belongs to.
  let crop = null;
  let variety = null;
  let yoyRows = [];
  let seasonRows = [];
  const sel = () => `${crop}:${variety}`;

  // ---------- line chart ----------
  function yoyOption(p, rows, { resetZoom }) {
    const months = rows.map((r) => r.month);
    const opt = {
      animationDurationUpdate: 650,
      animationEasingUpdate: "cubicInOut",
      textStyle: { fontFamily: p.font },
      grid: { left: 8, right: 18, top: 16, bottom: 64, containLabel: true },
      tooltip: {
        ...tooltipBase(p),
        trigger: "axis",
        axisPointer: { type: "line", lineStyle: { color: p.muted, type: "dashed" } },
        formatter: (items) => {
          const list = Array.isArray(items) ? items : [items];
          if (!list.length) return "";
          const i = list[0].dataIndex;
          const r = rows[i];
          if (!r) return "";
          return el("div", { class: "tr-tip" },
            el("div", { class: "tr-tip-head", text: longMonth(r.month) }),
            tipRow(p.accent, "This year", formatRs(r.wavg_modal), false),
            tipRow(p.muted, prevYearMonth(r.month), formatRs(r.prev_year_modal), true));
        },
      },
      xAxis: {
        type: "category",
        boundaryGap: false,
        data: months,
        axisLine: { lineStyle: { color: p.line } },
        axisTick: { show: false },
        axisLabel: { color: p.muted, formatter: shortMonth, hideOverlap: true },
      },
      yAxis: {
        type: "value",
        scale: true,
        splitNumber: 4,
        axisLabel: { color: p.muted, formatter: (v) => formatRs(v) },
        splitLine: { lineStyle: { color: p.rule, type: [3, 5] } },
      },
      dataZoom: [
        { type: "inside", id: "dz-inside", filterMode: "none" },
        {
          type: "slider", id: "dz-slider", filterMode: "none",
          height: 22, bottom: 10,
          borderColor: p.line,
          backgroundColor: "transparent",
          fillerColor: alpha(p.accent, .14),
          dataBackground: { lineStyle: { color: p.muted, opacity: .6 }, areaStyle: { color: p.muted, opacity: .12 } },
          selectedDataBackground: { lineStyle: { color: p.accent }, areaStyle: { color: p.accent, opacity: .2 } },
          handleStyle: { color: p.surface, borderColor: p.accent },
          moveHandleStyle: { color: p.accent, opacity: .5 },
          emphasis: { handleStyle: { borderColor: p.accent }, moveHandleStyle: { color: p.accent, opacity: .8 } },
          textStyle: { color: p.muted },
          labelFormatter: (_v, s) => shortMonth(s),
          brushSelect: false,
        },
      ],
      series: [
        {
          id: "prev", name: "Previous year", type: "line",
          data: rows.map((r) => num(r.prev_year_modal)),
          showSymbol: false, smooth: .25, connectNulls: false, z: 2,
          lineStyle: { color: p.muted, width: 2, type: [6, 5] },
          itemStyle: { color: p.muted },
          emphasis: { disabled: true },
        },
        {
          id: "now", name: "This year", type: "line",
          data: rows.map((r) => num(r.wavg_modal)),
          showSymbol: false, symbol: "circle", symbolSize: 8, smooth: .25, z: 3,
          lineStyle: { color: p.accent, width: 3 },
          itemStyle: { color: p.accent, borderColor: p.surface, borderWidth: 2 },
          areaStyle: { color: alpha(p.accent, .12) },
          emphasis: { disabled: true },
          markPoint: rows.length ? {
            symbol: "circle", symbolSize: 10, animation: false,
            itemStyle: { color: p.accent, borderColor: p.surface, borderWidth: 2 },
            label: { show: false },
            data: [{ coord: [rows.length - 1, num(rows[rows.length - 1].wavg_modal)] }],
          } : undefined,
        },
      ],
    };
    if (resetZoom) {
      const start = Math.max(0, rows.length - INITIAL_WINDOW);
      opt.dataZoom[0].startValue = start; opt.dataZoom[0].endValue = rows.length - 1;
      opt.dataZoom[1].startValue = start; opt.dataZoom[1].endValue = rows.length - 1;
    }
    return opt;
  }

  // ---------- seasonality ----------
  /** The two highest months, in calendar order (display only). */
  function topTwo(rows) {
    return rows
      .filter((r) => num(r.avg_modal) !== null)
      .sort((a, b) => num(b.avg_modal) - num(a.avg_modal))
      .slice(0, 2)
      .map((r) => Number(r.calendar_month))
      .sort((a, b) => a - b);
  }

  function peakText(peaks) {
    if (!peaks.length) return "";
    if (peaks.length === 1) return `${MON[peaks[0] - 1]} peak`;
    const [a, b] = peaks;
    if (b - a === 1) return `${MON[a - 1]}–${MON[b - 1]} peak`;
    if (a === 1 && b === 12) return "Dec–Jan peak";
    return `${MON[a - 1]} & ${MON[b - 1]} peaks`;
  }

  function seasonOption(p, rows) {
    const byMonth = new Map(rows.map((r) => [Number(r.calendar_month), r]));
    const peaks = new Set(topTwo(rows));
    const data = MON.map((_, i) => {
      const r = byMonth.get(i + 1);
      const v = r ? num(r.avg_modal) : null;
      return {
        value: v,
        itemStyle: { color: peaks.has(i + 1) ? p.accent : alpha(p.accent, .55) },
      };
    });
    return {
      animationDurationUpdate: 650,
      animationEasingUpdate: "cubicInOut",
      textStyle: { fontFamily: p.font },
      grid: { left: 4, right: 8, top: 14, bottom: 4, containLabel: true },
      tooltip: {
        ...tooltipBase(p),
        trigger: "axis",
        axisPointer: { type: "shadow", shadowStyle: { color: alpha(p.accent, .08) } },
        formatter: (items) => {
          const list = Array.isArray(items) ? items : [items];
          if (!list.length) return "";
          const i = list[0].dataIndex;
          const r = byMonth.get(i + 1);
          const years = r && r.n_years != null ? `Average over ${r.n_years} ${Number(r.n_years) === 1 ? "year" : "years"}` : "No data";
          return el("div", { class: "tr-tip" },
            el("div", { class: "tr-tip-head", text: MONTH[i] }),
            tipRow(p.accent, "Average price", formatRs(r ? r.avg_modal : null), false),
            el("div", { class: "tr-tip-note", text: years }));
        },
      },
      xAxis: {
        type: "category",
        data: MON.map((m) => m[0]),
        axisLine: { lineStyle: { color: p.line } },
        axisTick: { show: false },
        axisLabel: { color: p.muted, interval: 0 },
      },
      yAxis: {
        type: "value",
        splitNumber: 3,
        axisLabel: { color: p.muted, formatter: (v) => formatRs(v) },
        splitLine: { lineStyle: { color: p.rule, type: [3, 5] } },
      },
      series: [{
        id: "season", type: "bar", data, barWidth: "62%",
        itemStyle: { borderRadius: [3, 3, 0, 0] },
        emphasis: { disabled: true },
      }],
    };
  }

  function renderSeasonLabel(rows) {
    peakLabel.textContent = peakText(topTwo(rows));
  }

  // ---------- state ranking ----------
  function renderRanking(rows) {
    const body = rankTable.tBodies[0];
    const max = Math.max(...rows.map((r) => num(r.wavg_modal) || 0), 0);
    body.replaceChildren(...rows.map((r) => {
      const rank = Number(r.rank);
      const medal = rank >= 1 && rank <= 3 ? ` is-medal medal-${rank}` : "";
      const v = num(r.wavg_modal);
      const width = max > 0 && v !== null ? Math.max(2, (v / max) * 100) : 0;
      return el("tr", {},
        el("td", { class: "tr-col-rank" }, el("span", { class: `tr-chip${medal}`, text: String(r.rank) })),
        el("td", { class: "tr-state" },
          el("span", { class: "tr-state-name", text: r.state_name }),
          el("span", { class: "tr-bar", attrs: { "aria-hidden": "true", style: `--w:${width.toFixed(1)}%` } })),
        el("td", { class: "tr-col-price", text: formatRs(r.wavg_modal) }));
    }));
  }

  // ---------- loaders ----------
  async function refreshYoy(key, params) {
    const done = showLoading(pYoy.node);
    try {
      const data = await loadYoy("/api/trends/yoy", params);
      if (data === STALE || key !== sel()) return;
      if (data === null) throw new Error("Could not read the price history.");
      yoyRows = data;
      if (!data.length) showMessage(pYoy, MSG_NO_HISTORY);
      else {
        showBody(pYoy);
        yoyChart.resize();
        yoyChart.setOption(yoyOption(palette(), data, { resetZoom: true }));
      }
    } catch (err) {
      if (key === sel()) { yoyRows = []; showMessage(pYoy, errorText(err), "warn"); }
    } finally {
      done();
    }
  }

  async function refreshSeason(key, params) {
    const done = showLoading(pSeason.node);
    try {
      const data = await loadSeason("/api/trends/seasonality", params);
      if (data === STALE || key !== sel()) return;
      if (data === null) throw new Error("Could not read the seasonal prices.");
      seasonRows = data;
      renderSeasonLabel(data);
      if (!data.length) showMessage(pSeason, MSG_NO_HISTORY);
      else {
        showBody(pSeason);
        seasonChart.resize();
        seasonChart.setOption(seasonOption(palette(), data));
      }
    } catch (err) {
      if (key === sel()) { seasonRows = []; peakLabel.textContent = ""; showMessage(pSeason, errorText(err), "warn"); }
    } finally {
      done();
    }
  }

  function refreshCharts() {
    const params = { commodity_id: crop, variety_id: variety };
    refreshYoy(sel(), params);
    refreshSeason(sel(), params);
  }

  async function refreshRanking() {
    const key = sel();
    const from = fromIn.value;
    const to = toIn.value;
    if (!from || !to) {
      loadRanking.cancel(); // a ranking still loading for the old dates must not replace this card
      showMessage(pRank, MSG_NO_RANGE);
      return;
    }
    const done = showLoading(pRank.node);
    try {
      const data = await loadRanking("/api/trends/state-ranking",
        { commodity_id: crop, variety_id: variety, date_from: from, date_to: to });
      if (data === STALE || key !== sel()) return;
      if (data === null) throw new Error("Could not read the state ranking.");
      if (!data.length) showMessage(pRank, MSG_NO_RANGE);
      else { showBody(pRank); renderRanking(data); }
    } catch (err) {
      if (key === sel()) showMessage(pRank, errorText(err), "warn");
    } finally {
      done();
    }
  }

  function refreshAll() {
    const v = varSel.options[varSel.selectedIndex];
    const c = cropSel.options[cropSel.selectedIndex];
    subtitle.textContent = c && v ? `${c.textContent} · ${v.textContent} (national)` : "";
    refreshCharts();
    refreshRanking();
  }

  function showNoVarieties() {
    yoyRows = []; seasonRows = [];
    peakLabel.textContent = "";
    subtitle.textContent = "";
    showMessage(pYoy, MSG_NO_HISTORY);
    showMessage(pSeason, MSG_NO_HISTORY);
    showMessage(pRank, MSG_NO_RANGE);
  }

  async function onCrop() {
    crop = Number(cropSel.value);
    variety = null;
    const key = sel();
    varSel.disabled = true;
    try {
      const data = await loadVarieties("/api/varieties", { commodity_id: crop });
      if (data === STALE || key !== sel()) return;
      if (data === null) throw new Error("Could not read the varieties.");
      varSel.replaceChildren(...data.map((v) =>
        el("option", { text: v.variety_name, attrs: { value: v.variety_id } })));
      if (!data.length) { showNoVarieties(); return; }
      varSel.disabled = false;
      varSel.selectedIndex = 0; // default: most active variety (first row of /api/varieties)
      variety = Number(varSel.value);
      refreshAll();
    } catch (err) {
      if (key !== sel()) return;
      varSel.replaceChildren();
      showMessage(pYoy, errorText(err), "warn");
      showMessage(pSeason, errorText(err), "warn");
      showMessage(pRank, errorText(err), "warn");
    }
  }

  cropSel.addEventListener("change", onCrop);
  varSel.addEventListener("change", () => { variety = Number(varSel.value); refreshAll(); });
  fromIn.addEventListener("change", refreshRanking);
  toIn.addEventListener("change", refreshRanking);

  // Charts take their colours from the theme's CSS variables.
  window.addEventListener("themechange", () => {
    const p = palette();
    if (yoyRows.length) yoyChart.setOption(yoyOption(p, yoyRows, { resetZoom: false }));
    if (seasonRows.length) seasonChart.setOption(seasonOption(p, seasonRows));
  });

  // ---------- initial data ----------
  const [meta, crops] = await Promise.all([getJSON("/api/meta"), getJSON("/api/commodities")]);
  if (!meta || !crops) throw new Error("Could not read the crop list.");

  // State ranking defaults: the 12 calendar months up to as_of, starting on the first of a month
  // (as_of 2026-05-31 -> 2025-06-01 .. 2026-05-31).
  const asOf = /^(\d{4})-(\d{2})-(\d{2})/.exec(meta.as_of || "");
  if (asOf) {
    const y = Number(asOf[1]), m = Number(asOf[2]);
    const fy = m === 12 ? y : y - 1, fm = m === 12 ? 1 : m + 1;
    fromIn.value = `${fy}-${String(fm).padStart(2, "0")}-01`;
    toIn.value = `${asOf[1]}-${asOf[2]}-${asOf[3]}`;
    fromIn.max = toIn.value;
    toIn.max = toIn.value;
  }

  if (!crops.length) {
    pageMsg.hidden = false;
    top.hidden = true;
    pRank.node.hidden = true;
    messageCard(pageMsg, MSG_NO_HISTORY);
    return;
  }
  cropSel.replaceChildren(...crops.map((c) =>
    el("option", { text: c.commodity_name, attrs: { value: c.commodity_id } })));
  cropSel.selectedIndex = 0;
  await onCrop();
}
