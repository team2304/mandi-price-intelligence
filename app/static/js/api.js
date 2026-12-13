// Fetch helpers. getJSON builds the query string and turns non-2xx into ApiError.
// latest(key) makes sure only the most recently started call for a key reaches the UI.

export class ApiError extends Error {
  constructor(status, detail) {
    super(describe(status, detail));
    this.name = "ApiError";
    this.status = status;   // HTTP status, or 0 when the server could not be reached
    this.detail = detail;   // FastAPI "detail" (string or validation list) or a fallback string
  }
}

function describe(status, detail) {
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    const msgs = detail.map((d) => (d && d.msg) || "").filter(Boolean);
    if (msgs.length) return msgs.join("; ");
  }
  return status ? `Request failed (${status})` : "Could not reach the server.";
}

/** Sentinel returned by latest() wrappers for superseded calls; callers ignore it. */
export const STALE = Symbol("STALE");

function buildUrl(path, params) {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) {
    if (v === null || v === undefined) continue;
    if (Array.isArray(v)) v.forEach((item) => item != null && qs.append(k, String(item)));
    else qs.append(k, String(v));
  }
  const s = qs.toString();
  return s ? `${path}${path.includes("?") ? "&" : "?"}${s}` : path;
}

/**
 * GET path?params as JSON. Null/undefined params are skipped.
 * Throws ApiError{status, detail} on non-2xx or network failure; an abort rethrows the AbortError.
 */
export async function getJSON(path, params, { signal } = {}) {
  let res;
  try {
    res = await fetch(buildUrl(path, params), { signal, headers: { Accept: "application/json" } });
  } catch (err) {
    if (err && err.name === "AbortError") throw err;
    throw new ApiError(0, "Could not reach the server.");
  }

  let body = null;
  const text = await res.text().catch((err) => {
    if (err && err.name === "AbortError") throw err;
    return "";
  });
  if (text) {
    try { body = JSON.parse(text); } catch { body = null; }
  }

  if (!res.ok) {
    const detail = body && body.detail !== undefined ? body.detail : res.statusText || "";
    throw new ApiError(res.status, detail);
  }
  return body;
}

const inflight = new Map(); // key -> { controller } of the newest call

/**
 * latest("sell-results") returns (path, params) => Promise<data | STALE>.
 * Starting a call aborts the previous one with the same key; only the newest call resolves to
 * data, older ones resolve to STALE. Errors of the newest call are thrown as usual.
 * load.cancel() supersedes the in-flight call without starting a new one (it resolves to STALE).
 */
export function latest(key) {
  const load = async function (path, params) {
    const prev = inflight.get(key);
    if (prev) prev.controller.abort();
    const mine = { controller: new AbortController() };
    inflight.set(key, mine);

    const isCurrent = () => inflight.get(key) === mine;
    try {
      const data = await getJSON(path, params, { signal: mine.controller.signal });
      return isCurrent() ? data : STALE;
    } catch (err) {
      if (!isCurrent() || (err && err.name === "AbortError")) return STALE;
      throw err;
    } finally {
      if (isCurrent()) inflight.delete(key);
    }
  };
  load.cancel = () => {
    const prev = inflight.get(key);
    if (prev) prev.controller.abort();
    inflight.delete(key);
  };
  return load;
}
