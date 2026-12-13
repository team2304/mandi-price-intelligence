// Map for "Where to sell": MapLibre over keyless OpenFreeMap tiles, recoloured per theme.
// Draws the home market, the radius ring, candidate markets (coloured/sized by net gain), a pulse on
// the top-ranked market and a dashed line to it from home. If the basemap cannot load, it falls back
// to a plain background in the theme's --map colour and keeps every overlay.
// All geometry here is display-only; the numbers come from SQL rows.
import { el, cssVar, formatRs, formatKm, formatSigned } from "./ui.js";
import { currentTheme } from "./theme.js";

const STYLE_URL = "https://tiles.openfreemap.org/styles/positron";
const LOAD_TIMEOUT_MS = 8000;
// Basemap errors after a good load: this many within the window switch to the plain fallback.
const TILE_ERROR_LIMIT = 3;
const TILE_ERROR_WINDOW_MS = 10000;
const INDIA = { center: [79, 22.5], zoom: 3.6 };

const SRC = { ring: "sell-ring", markets: "sell-markets", link: "sell-link" };
const LYR = {
  ringFill: "sell-ring-fill", ringLine: "sell-ring-line", link: "sell-link-line",
  pulse: "sell-pulse", markets: "sell-markets-dot", highlight: "sell-highlight",
};

// Basemap tones: parchment for the ledger, soil for dark. Applied with setPaintProperty.
const TONES = {
  light: {
    bg: "#efe5c9", water: "#bccadb", waterLine: "#a9bad0", green: "#e2d8b5", resid: "#e9dec1",
    building: "#e0d3b1", roadMinor: "#f7efdc", roadMajor: "#fbf5e4", casing: "#d6c49c",
    rail: "#d7c8a4", boundary: "#9c7f5a", text: "#3b4660", textWater: "#4a5f86", halo: "#f3ead3",
  },
  dark: {
    bg: "#2a1d13", water: "#172327", waterLine: "#1d2d33", green: "#2e2316", resid: "#2f2219",
    building: "#36271a", roadMinor: "#3a2a1d", roadMajor: "#4a3725", casing: "#3a2a1c",
    rail: "#3a2a1d", boundary: "#7d664a", text: "#b9a88f", textWater: "#7d97a6", halo: "#1f150e",
  },
};

/** 64-point circle polygon around [lng, lat] with radius km (spherical earth; display only). */
function circlePolygon([lng, lat], km, points = 64) {
  const R = 6371.0088;
  const d = km / R;
  const φ1 = (lat * Math.PI) / 180;
  const λ1 = (lng * Math.PI) / 180;
  const ring = [];
  for (let i = 0; i <= points; i++) {
    const θ = (i / points) * 2 * Math.PI;
    const φ2 = Math.asin(Math.sin(φ1) * Math.cos(d) + Math.cos(φ1) * Math.sin(d) * Math.cos(θ));
    const λ2 = λ1 + Math.atan2(Math.sin(θ) * Math.sin(d) * Math.cos(φ1), Math.cos(d) - Math.sin(φ1) * Math.sin(φ2));
    ring.push([((λ2 * 180) / Math.PI + 540) % 360 - 180, (φ2 * 180) / Math.PI]);
  }
  return { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [ring] } };
}

const fc = (features = []) => ({ type: "FeatureCollection", features });
const num = (v) => (v === null || v === undefined || v === "" ? null : Number(v));

export function createMap(container) {
  const state = {
    home: null, homeLabel: "", radius: null, rows: [], highlighted: null,
    basemap: "loading", // loading | ok | fallback
    tileErrors: [], // timestamps of recent basemap errors (sliding window)
  };
  let onSelectCb = null;
  let pulseFrame = 0;

  container.classList.add("sell-map");
  const canvasHost = el("div", { class: "sell-map-canvas" });
  const note = el("div", { class: "sell-map-note", attrs: { hidden: true } });
  container.replaceChildren(canvasHost, note);

  // Without a map the results panel still works: show a note and hand back a do-nothing API.
  function unavailable() {
    note.textContent = "Map unavailable. The ranked list still shows every market.";
    note.hidden = false;
    const noop = () => {};
    return { setHome: noop, setRadius: noop, setMarkets: noop, highlight: noop, onSelect: noop, retheme: noop };
  }

  // The map library itself failed to load.
  if (typeof maplibregl === "undefined") return unavailable();

  let map;
  try {
    map = new maplibregl.Map({
      container: canvasHost,
      style: STYLE_URL,
      center: INDIA.center,
      zoom: INDIA.zoom,
      minZoom: 2.5,
      maxZoom: 13,
      attributionControl: false,
      dragRotate: false,
      pitchWithRotate: false,
      touchPitch: false,
      cooperativeGestures: false,
    });
  } catch (err) {
    // MapLibre throws here when the browser cannot create a WebGL context (GPU off, old device).
    console.warn("Map could not start (WebGL unavailable?)", err);
    canvasHost.replaceChildren();
    return unavailable();
  }
  map.touchZoomRotate.disableRotation();
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  // The positron style carries the OpenFreeMap / OpenMapTiles / OpenStreetMap credits; the fallback
  // style repeats the OpenStreetMap credit so attribution never disappears.
  map.addControl(new maplibregl.AttributionControl({ compact: false }), "bottom-right");

  const homeEl = el("div", { class: "sell-home-marker" },
    el("span", { class: "sell-home-dot", attrs: { "aria-hidden": "true" } }),
    el("span", { class: "sell-home-tag", text: "You" }));
  const homeMarker = new maplibregl.Marker({ element: homeEl, anchor: "center" });

  const popup = new maplibregl.Popup({
    closeButton: false, closeOnClick: false, offset: 12, className: "sell-popup", maxWidth: "260px",
  });

  // ---------- basemap: load, recolour, fall back ----------

  const loadTimer = setTimeout(() => {
    if (state.basemap === "loading") useFallback();
  }, LOAD_TIMEOUT_MS);

  // The basemap counts as working once the map has fully loaded or its first vector tile arrived
  // (a slow software-rendered "load" must not trigger the fallback).
  function basemapOk() {
    if (state.basemap !== "loading") return;
    state.basemap = "ok";
    clearTimeout(loadTimer);
  }
  map.on("load", basemapOk);
  map.on("data", (e) => {
    if (e && e.dataType === "source" && e.tile && e.sourceId && !Object.values(SRC).includes(e.sourceId)) {
      basemapOk();
      state.tileErrors = []; // tiles are arriving again: earlier errors were transient
    }
  });

  map.on("error", (e) => {
    const src = e && e.sourceId;
    if (src && Object.values(SRC).includes(src)) return; // our own GeoJSON never errors in practice
    if (state.basemap === "loading") { useFallback(); return; }
    if (state.basemap !== "ok") return;
    // Only a burst of errors drops a working basemap; scattered ones over a long session do not.
    const now = Date.now();
    state.tileErrors = state.tileErrors.filter((t) => now - t < TILE_ERROR_WINDOW_MS);
    state.tileErrors.push(now);
    if (state.tileErrors.length >= TILE_ERROR_LIMIT) useFallback();
  });

  // Plain background in the theme's --map colour. The empty "credit" source (used by an invisible
  // layer, so MapLibre lists it) keeps the OpenStreetMap credit in the attribution control.
  function fallbackStyle() {
    return {
      version: 8,
      sources: {
        credit: { type: "geojson", data: fc(), attribution: "© OpenStreetMap contributors" },
      },
      layers: [
        { id: "background", type: "background", paint: { "background-color": cssVar("--map") || TONES[currentTheme()].bg } },
        { id: "credit", type: "circle", source: "credit", paint: { "circle-opacity": 0 } },
      ],
    };
  }

  function useFallback() {
    if (state.basemap === "fallback") return;
    state.basemap = "fallback";
    clearTimeout(loadTimer);
    note.textContent = "Map tiles unavailable: showing markets on a plain background.";
    note.hidden = false;
    map.setStyle(fallbackStyle(), { diff: false });
  }

  // Every (re)load of a style needs our layers and the theme colours again.
  map.on("style.load", () => {
    recolourBasemap();
    addOverlay();
    renderAll();
  });

  function setPaint(layerId, prop, value) {
    try { map.setPaintProperty(layerId, prop, value); } catch { /* layer lacks the property */ }
  }

  function recolourBasemap() {
    const t = TONES[currentTheme()];
    const style = map.getStyle();
    if (!style || !style.layers) return;
    for (const layer of style.layers) {
      const id = layer.id;
      if (id.startsWith("sell-")) continue;
      if (layer.type === "background") {
        setPaint(id, "background-color", state.basemap === "fallback" ? (cssVar("--map") || t.bg) : t.bg);
      } else if (layer.type === "fill") {
        let c = t.resid;
        if (/water/.test(id)) c = t.water;
        else if (/park|wood|grass|glacier|ice/.test(id)) c = t.green;
        else if (/building/.test(id)) c = t.building;
        else if (/pier|aeroway/.test(id)) c = t.bg;
        setPaint(id, "fill-color", c);
        if (/building/.test(id)) setPaint(id, "fill-outline-color", t.casing);
      } else if (layer.type === "line") {
        let c = t.roadMinor;
        if (/waterway/.test(id)) c = t.waterLine;
        else if (/boundary/.test(id)) c = t.boundary;
        else if (/casing/.test(id)) c = t.casing;
        else if (/rail/.test(id)) c = t.rail;
        else if (/motorway|major/.test(id)) c = t.roadMajor;
        else if (/pier/.test(id)) c = t.bg;
        setPaint(id, "line-color", c);
      } else if (layer.type === "symbol") {
        setPaint(id, "text-color", /water/.test(id) ? t.textWater : t.text);
        setPaint(id, "text-halo-color", t.halo);
      } else if (layer.type === "raster") {
        setPaint(id, "raster-opacity", currentTheme() === "dark" ? 0.25 : 0.5);
      }
    }
  }

  // ---------- overlay layers ----------

  function colours() {
    return {
      good: cssVar("--good") || "#2e7d32",
      bad: cssVar("--bad") || "#c0392b",
      gold: cssVar("--gold") || "#c9a14a",
      accent: cssVar("--accent") || "#7b1e22",
      ink: cssVar("--ink") || "#1d2b4a",
      muted: cssVar("--muted") || "#5b6782",
      edge: currentTheme() === "dark" ? "#1f150e" : "#fbf5e4",
    };
  }

  function addOverlay() {
    const c = colours();
    if (!map.getSource(SRC.ring)) map.addSource(SRC.ring, { type: "geojson", data: fc() });
    if (!map.getSource(SRC.link)) map.addSource(SRC.link, { type: "geojson", data: fc() });
    if (!map.getSource(SRC.markets)) map.addSource(SRC.markets, { type: "geojson", data: fc(), promoteId: "mandi_id" });

    if (!map.getLayer(LYR.ringFill)) {
      map.addLayer({ id: LYR.ringFill, type: "fill", source: SRC.ring,
        paint: { "fill-color": c.gold, "fill-opacity": 0.09 } });
    }
    if (!map.getLayer(LYR.ringLine)) {
      map.addLayer({ id: LYR.ringLine, type: "line", source: SRC.ring,
        paint: { "line-color": c.gold, "line-width": 1.6, "line-dasharray": [3, 3] } });
    }
    if (!map.getLayer(LYR.link)) {
      map.addLayer({ id: LYR.link, type: "line", source: SRC.link,
        layout: { "line-cap": "round" },
        paint: { "line-color": c.accent, "line-width": 2, "line-dasharray": [2, 2] } });
    }
    if (!map.getLayer(LYR.pulse)) {
      map.addLayer({ id: LYR.pulse, type: "circle", source: SRC.markets,
        filter: ["==", ["get", "rank"], 1],
        paint: { "circle-radius": 10, "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": c.good,
          "circle-stroke-width": 2, "circle-stroke-opacity": 0.8 } });
    }
    if (!map.getLayer(LYR.markets)) {
      map.addLayer({ id: LYR.markets, type: "circle", source: SRC.markets,
        layout: { "circle-sort-key": ["-", 0, ["get", "rank"]] },
        paint: markerPaint(c) });
    }
    if (!map.getLayer(LYR.highlight)) {
      map.addLayer({ id: LYR.highlight, type: "circle", source: SRC.markets,
        filter: ["==", ["get", "mandi_id"], -1],
        paint: { "circle-radius": ["+", ["get", "size"], 6], "circle-color": "rgba(0,0,0,0)",
          "circle-stroke-color": c.ink, "circle-stroke-width": 2.5 } });
    }
    startPulse();
  }

  function markerPaint(c) {
    return {
      "circle-radius": ["get", "size"],
      "circle-color": ["match", ["get", "tone"], "good", c.good, "bad", c.bad, c.muted],
      "circle-opacity": ["case", ["==", ["get", "rank"], 1], 1, 0.82],
      "circle-stroke-color": c.edge,
      "circle-stroke-width": 1.5,
    };
  }

  function rethemeOverlay() {
    const c = colours();
    if (!map.getLayer(LYR.markets)) return;
    setPaint(LYR.ringFill, "fill-color", c.gold);
    setPaint(LYR.ringLine, "line-color", c.gold);
    setPaint(LYR.link, "line-color", c.accent);
    setPaint(LYR.pulse, "circle-stroke-color", c.good);
    for (const [k, v] of Object.entries(markerPaint(c))) setPaint(LYR.markets, k, v);
    setPaint(LYR.highlight, "circle-stroke-color", c.ink);
  }

  // The pulse animates only while there is a rank-1 market to pulse and the map can be seen
  // (its tab is active and the page is visible); otherwise the frame loop stops.
  function topRow() {
    return state.rows.find((r) => Number(r.rank) === 1 && num(r.latitude) !== null) || null;
  }

  function pulseWanted() {
    return !!map.getLayer(LYR.pulse) && !!topRow() && !document.hidden && container.offsetParent !== null
      && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function stopPulse() {
    cancelAnimationFrame(pulseFrame);
    pulseFrame = 0;
  }

  function startPulse() {
    if (pulseFrame) return; // already running
    if (!pulseWanted()) return;
    const t0 = performance.now();
    const tick = (now) => {
      if (!pulseWanted()) { pulseFrame = 0; return; }
      const p = ((now - t0) % 1800) / 1800;
      setPaint(LYR.pulse, "circle-radius", sizeOf(topRow()) + 2 + p * 16);
      setPaint(LYR.pulse, "circle-stroke-opacity", 0.9 * (1 - p));
      pulseFrame = requestAnimationFrame(tick);
    };
    pulseFrame = requestAnimationFrame(tick);
  }

  // Restart when the page or the tab becomes visible again (the loop stopped itself meanwhile).
  document.addEventListener("visibilitychange", () => (document.hidden ? stopPulse() : startPulse()));

  // ---------- data -> GeoJSON ----------

  let maxAbsGain = 0;
  function sizeOf(r) {
    const g = num(r.net_gain);
    const top = Number(r.rank) === 1;
    if (g === null || maxAbsGain === 0) return top ? 9 : 6;
    const s = 5 + 7 * Math.min(1, Math.abs(g) / maxAbsGain);
    return top ? Math.max(9, s) : s;
  }

  function marketFeatures() {
    const valid = state.rows.filter((r) => num(r.latitude) !== null && num(r.longitude) !== null);
    maxAbsGain = valid.reduce((m, r) => Math.max(m, Math.abs(num(r.net_gain) ?? 0)), 0);
    return valid.map((r) => {
      const g = num(r.net_gain);
      return {
        type: "Feature",
        id: Number(r.mandi_id),
        properties: {
          mandi_id: Number(r.mandi_id),
          rank: Number(r.rank),
          tone: g === null ? "flat" : g > 0 ? "good" : g < 0 ? "bad" : "flat",
          size: sizeOf(r),
        },
        geometry: { type: "Point", coordinates: [num(r.longitude), num(r.latitude)] },
      };
    });
  }

  function setData(srcId, data) {
    const src = map.getSource(srcId);
    if (src) src.setData(data);
  }

  function renderAll() {
    if (!map.getSource(SRC.markets)) return;
    setData(SRC.ring, state.home && state.radius ? fc([circlePolygon(state.home, state.radius)]) : fc());
    setData(SRC.markets, fc(marketFeatures()));
    const top = state.rows.find((r) => Number(r.rank) === 1 && num(r.latitude) !== null);
    setData(SRC.link, state.home && top ? fc([{ type: "Feature", properties: {},
      geometry: { type: "LineString", coordinates: [state.home, [num(top.longitude), num(top.latitude)]] } }]) : fc());
    applyHighlight();
    startPulse(); // no-op when already running or when there is no rank-1 market
  }

  function applyHighlight() {
    if (!map.getLayer(LYR.highlight)) return;
    map.setFilter(LYR.highlight, ["==", ["get", "mandi_id"], state.highlighted ?? -1]);
  }

  function fitRing() {
    if (!state.home || !state.radius) return;
    const coords = circlePolygon(state.home, state.radius, 32).geometry.coordinates[0];
    const b = coords.reduce((acc, [x, y]) => [
      Math.min(acc[0], x), Math.min(acc[1], y), Math.max(acc[2], x), Math.max(acc[3], y),
    ], [Infinity, Infinity, -Infinity, -Infinity]);
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 36, duration: reduce ? 0 : 700, maxZoom: 11 });
  }

  // ---------- interaction ----------

  function rowById(id) {
    return state.rows.find((r) => Number(r.mandi_id) === Number(id)) || null;
  }

  function tooltip(r) {
    const g = num(r.net_gain);
    return el("div", { class: "sell-tip" },
      el("div", { class: "sell-tip-name", text: r.mandi_name }),
      el("div", { class: "sell-tip-meta" },
        el("span", { text: formatRs(r.modal_price) }),
        el("span", { text: formatKm(r.distance_km) }),
        el("span", {
          class: g === null ? "" : g > 0 ? "is-good" : g < 0 ? "is-bad" : "",
          text: g === null ? "no gain figure" : `${formatSigned(g)} gain`,
        })));
  }

  map.on("mousemove", LYR.markets, (e) => {
    const f = e.features && e.features[0];
    if (!f) return;
    map.getCanvas().style.cursor = "pointer";
    const r = rowById(f.properties.mandi_id);
    if (!r) return;
    popup.setLngLat(f.geometry.coordinates).setDOMContent(tooltip(r)).addTo(map);
  });
  map.on("mouseleave", LYR.markets, () => {
    map.getCanvas().style.cursor = "";
    popup.remove();
  });
  map.on("click", LYR.markets, (e) => {
    const f = e.features && e.features[0];
    if (!f) return;
    const id = Number(f.properties.mandi_id);
    api.highlight(id);
    if (onSelectCb) onSelectCb(id);
  });

  // Keep the canvas sized to its panel (the panel height follows the results column).
  if (typeof ResizeObserver !== "undefined") {
    new ResizeObserver(() => { map.resize(); startPulse(); }).observe(container);
  }

  const api = {
    setHome(lngLat, label) {
      state.home = lngLat ? [Number(lngLat[0]), Number(lngLat[1])] : null;
      state.homeLabel = label || "";
      if (state.home) {
        homeEl.title = state.homeLabel;
        homeEl.setAttribute("aria-label", `Your market: ${state.homeLabel}`);
        homeMarker.setLngLat(state.home).addTo(map);
      } else {
        homeMarker.remove();
      }
      renderAll();
      fitRing();
    },
    setRadius(km) {
      const changed = state.radius !== Number(km);
      state.radius = Number(km);
      renderAll();
      if (changed) fitRing();
    },
    setMarkets(rows) {
      state.rows = Array.isArray(rows) ? rows : [];
      if (state.highlighted !== null && !rowById(state.highlighted)) state.highlighted = null;
      popup.remove();
      renderAll();
    },
    highlight(mandiId) {
      state.highlighted = mandiId === null || mandiId === undefined ? null : Number(mandiId);
      applyHighlight();
      const r = state.highlighted !== null ? rowById(state.highlighted) : null;
      if (r && num(r.latitude) !== null) {
        const p = [num(r.longitude), num(r.latitude)];
        if (!map.getBounds().contains(p)) map.panTo(p, { duration: 400 });
      }
    },
    onSelect(cb) { onSelectCb = cb; },
    retheme() {
      if (map.isStyleLoaded()) {
        recolourBasemap();
        rethemeOverlay();
      } else {
        map.once("idle", () => { recolourBasemap(); rethemeOverlay(); });
      }
    },
  };
  return api;
}
