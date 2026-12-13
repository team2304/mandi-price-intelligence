"""Headless-Chrome smoke check of the Mandi Khata dashboard.

Usage: start the server (python app/server.py), then run
    python scripts/smoke_ui.py [--base http://localhost:8000]
Prints one PASS/FAIL line per named check and exits 0 if all pass, 1 otherwise.
Chrome comes from the CHROME environment variable (see scripts/cdp.py)."""
import argparse
import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp import Chrome  # noqa: E402

SELL_READY = ("!!document.querySelector('#view-sell .hero, #view-sell .sell-hero-slot .message-card')")
ALERTS_READY = ("!!document.querySelector('#view-alerts .alert-card') || "
                "(document.querySelector('#view-alerts .alerts-msg')?.textContent || '')"
                ".includes('No unusual prices on the latest day for this selection.')")
TRENDS_READY = "document.querySelectorAll('#view-trends canvas').length > 0"
TABS = [("sell", SELL_READY), ("alerts", ALERTS_READY), ("trends", TRENDS_READY)]
BLOCKED = ["*openfreemap.org*", "*fonts.googleapis.com*", "*fonts.gstatic.com*"]

results = []


def report(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  -- {detail}" if detail else ""), flush=True)


async def fresh(page, base, theme=None, tab="sell"):
    """Load the page with an empty or given stored theme."""
    await page.goto(f"{base}/#{tab}")
    if theme:
        await page.js(f"localStorage.setItem('mandi-theme', '{theme}')")
    else:
        await page.js("localStorage.removeItem('mandi-theme')")
    await page.reload()


async def check_tabs(page, base, theme):
    load_since = len(page.events)
    await fresh(page, base, theme)
    for tab, ready in TABS:
        name = f"{tab} tab renders in {theme} theme, no console errors"
        since = load_since if tab == "sell" else len(page.events)
        try:
            await page.js(f"document.querySelector('[data-tab={tab}]').click()")
            await page.wait_for(f"location.hash === '#{tab}' && !document.getElementById('view-{tab}').hidden")
            await page.wait_for(ready)
            await page.idle()
            actual = await page.js("document.documentElement.dataset.theme")
            probs = page.problems(since)  # the first tab also owns the page load
            ok = actual == theme and not probs
            report(name, ok, f"data-theme={actual}" + (f"; problems: {probs}" if probs else ""))
        except Exception as e:
            report(name, False, repr(e))


RADIUS_STATE = """({
    head: document.querySelector('#view-sell .results-head')?.textContent || '',
    radius: document.querySelector('#view-sell .results-radius')?.textContent || '',
    slider: document.getElementById('sell-radius').value,
    variety: document.querySelector('#view-sell .f-variety .sell-field-label')?.textContent || '',
    hero: !!document.querySelector('#view-sell .hero, #view-sell .sell-hero-slot .message-card'),
})"""


async def check_radius_race(page, base):
    """Radius 25 -> 300 -> 50 within 200 ms, with the 25 and 300 km requests held back (CDP Fetch)
    and released only after the 50 km results are on screen, so their responses arrive last.
    Latest-wins code must still show 50 km; code that lets an older response through shows 300/25."""
    name = "Review Focus 1: radius 25 -> 300 -> 50, older responses forced to arrive last, ends on 50 km"
    held, seen = [], []
    holding = True
    older = re.compile(r"[?&]radius_km=(25|300)(&|$)")

    async def on_paused(p):
        url = p["request"]["url"]
        seen.append(url)
        if holding and older.search(url):
            held.append((p["requestId"], url))
            return
        try:
            await page.cmd("Fetch.continueRequest", requestId=p["requestId"])
        except RuntimeError:
            pass  # request was cancelled by the page meanwhile

    try:
        await fresh(page, base, "light")
        await page.wait_for(SELL_READY)
        await page.idle()
        since = len(page.events)
        page.handlers["Fetch.requestPaused"] = on_paused
        await page.cmd("Fetch.enable", patterns=[{"urlPattern": "*/api/*", "requestStage": "Request"}])
        await page.js("""new Promise((done) => {
            const r = document.getElementById('sell-radius');
            const set = (v) => { r.value = String(v); r.dispatchEvent(new Event('input', {bubbles: true}));
                                 r.dispatchEvent(new Event('change', {bubbles: true})); };
            set(25);
            setTimeout(() => set(300), 90);
            setTimeout(() => { set(50); done(true); }, 180);
        })""")
        # The 50 km load completes while the 25 and 300 km requests are still held.
        await page.wait_for("document.querySelector('#view-sell .results-radius')?.textContent === '50 km'"
                            " && !!document.querySelector('#view-sell .sell-row[data-id], #view-sell .sell-hero-slot .message-card')",
                            timeout=30)
        await asyncio.sleep(0.5)
        before = await page.js(RADIUS_STATE)
        # Now release the older requests: 300 km first, then 25 km, so the oldest lands last.
        holding = False
        for rid, url in sorted(held, key=lambda h: 0 if "radius_km=300" in h[1] else 1):
            try:
                await page.cmd("Fetch.continueRequest", requestId=rid)
            except RuntimeError:
                pass  # already aborted by latest(): nothing to deliver
            await asyncio.sleep(0.3)
        await page.idle()
        await asyncio.sleep(1.5)  # a late, superseded response would land in this window
        await page.idle()
        state = await page.js(RADIUS_STATE)
        probs = page.problems(since)
        ok = (len(held) >= 2 and state["radius"] == "50 km" and "Within 50 km" in state["head"]
              and state["slider"] == "50" and state["variety"] == "Variety (within 50 km)"
              and state["hero"] and not probs)
        report(name, ok, f"held back {len(held)} requests ({', '.join(u.split('/api/')[1] for _, u in held)}); "
               f"before release header={before['head']!r}; after release header={state['head']!r}; "
               f"variety label={state['variety']!r}" + (f"; problems: {probs}" if probs else ""))
    except Exception as e:
        report(name, False, repr(e))
    finally:
        holding = False
        page.handlers.pop("Fetch.requestPaused", None)
        for rid, _ in held:
            try:
                await page.cmd("Fetch.continueRequest", requestId=rid)
            except RuntimeError:
                pass
        await page.cmd("Fetch.disable")


async def check_offline_assets(page, base):
    name = "Review Focus 2: tiles and Google Fonts blocked, sell view still renders"
    try:
        await page.cmd("Network.setCacheDisabled", cacheDisabled=True)
        await page.cmd("Network.setBlockedURLs", urls=BLOCKED)
        since = len(page.events)
        await fresh(page, base, "light")
        await page.wait_for(SELL_READY, timeout=30)
        await page.wait_for("!!document.querySelector('#view-sell .sell-row[data-id]')", timeout=30)
        await page.wait_for("(document.querySelector('.sell-map-note:not([hidden])')?.textContent || '')"
                            ".includes('Map tiles unavailable')", timeout=20)
        await page.idle()
        await asyncio.sleep(1.0)  # let the fallback style and overlay draw
        info = await page.js("""(() => {
            const c = document.querySelector('#view-sell .sell-map-canvas');
            const b = c.getBoundingClientRect();
            return { x: b.left, y: b.top, w: b.width, h: b.height,
                     map: getComputedStyle(document.documentElement).getPropertyValue('--map').trim(),
                     home: !!document.querySelector('#view-sell .sell-home-marker'),
                     rows: document.querySelectorAll('#view-sell .sell-row[data-id]').length,
                     fontsBlockedOk: document.fonts.status };
        })()""")
        img = await page.screenshot()
        want = tuple(int(info["map"][i:i + 2], 16) for i in (1, 3, 5))
        x0, y0 = int(info["x"]), int(info["y"])
        corner = img.getpixel((x0 + 12, y0 + int(info["h"]) - 12))
        bg_ok = all(abs(a - b) <= 6 for a, b in zip(corner, want))
        # Overlay drawn on the plain background: a fair number of map pixels differ from it.
        crop = img.crop((x0, y0, x0 + int(info["w"]), y0 + int(info["h"])))
        drawn = sum(1 for p in crop.get_flattened_data() if max(abs(a - b) for a, b in zip(p, want)) > 30)
        exc = page.exceptions(since)
        ok = bg_ok and drawn > 500 and info["home"] and info["rows"] > 0 and not exc
        report(name, ok, f"map corner={corner} vs --map {info['map']}; overlay pixels={drawn}; "
               f"home marker={info['home']}; result rows={info['rows']}; uncaught exceptions={len(exc)}"
               + (f": {exc}" if exc else ""))
    except Exception as e:
        report(name, False, repr(e))
    finally:
        await page.cmd("Network.setBlockedURLs", urls=[])
        await page.cmd("Network.setCacheDisabled", cacheDisabled=False)


async def check_theme_persists(page, base):
    name = "theme choice persists across reload"
    try:
        await fresh(page, base, "light")
        await page.wait_for(SELL_READY)
        await page.js("document.getElementById('theme-toggle').click()")
        after_click = await page.js("[document.documentElement.dataset.theme, localStorage.getItem('mandi-theme')]")
        await page.reload()
        await page.wait_for(SELL_READY)
        after_reload = await page.js("[document.documentElement.dataset.theme, "
                                     "document.getElementById('theme-toggle').getAttribute('aria-checked')]")
        ok = after_click == ["dark", "dark"] and after_reload == ["dark", "true"]
        report(name, ok, f"after toggle {after_click}; after reload {after_reload}")
    except Exception as e:
        report(name, False, repr(e))


WEBGL_PROBE = """(() => {
    const c = document.createElement('canvas');
    try { return !!(c.getContext('webgl2') || c.getContext('webgl') || c.getContext('experimental-webgl')); }
    catch (e) { return false; }
})()"""


async def check_no_webgl(base):
    """A browser without WebGL (no GPU, no software fallback): the map cannot start, but the sell
    view must still show its hero (or message card) and ranked rows, with no uncaught exception."""
    name = "no WebGL: sell view still shows hero and result rows, no uncaught exceptions"
    try:
        async with Chrome(1400, 1000, port=9335, webgl=False) as page:
            since = len(page.events)
            await fresh(page, base, "light")
            webgl = await page.js(WEBGL_PROBE)
            if webgl:
                report(name, False, "WebGL is still available in this Chrome; the check cannot run")
                return
            try:
                await page.wait_for(SELL_READY + " && !!document.querySelector('#view-sell .sell-row[data-id]')",
                                    timeout=30)
                await page.idle()
            except TimeoutError:
                pass  # reported below with what is on screen
            info = await page.js("""({
                hero: !!document.querySelector('#view-sell .hero, #view-sell .sell-hero-slot .message-card'),
                rows: document.querySelectorAll('#view-sell .sell-row[data-id]').length,
                note: document.querySelector('#view-sell .sell-map-note:not([hidden])')?.textContent || '',
                failed: (document.getElementById('view-sell').textContent || '').includes('This view could not load'),
            })""")
            exc = page.exceptions(since)
            ok = info["hero"] and info["rows"] > 0 and not info["failed"] and not exc
            report(name, ok, f"webgl={webgl}; hero={info['hero']}; result rows={info['rows']}; "
                   f"view failed={info['failed']}; map note={info['note']!r}; uncaught exceptions={len(exc)}"
                   + (f": {exc}" if exc else ""))
    except Exception as e:
        report(name, False, repr(e))


async def main(base):
    async with Chrome(1400, 1000, port=9334) as page:
        for theme in ("light", "dark"):
            await check_tabs(page, base, theme)
        await check_radius_race(page, base)
        await check_offline_assets(page, base)
        await check_theme_persists(page, base)
    await check_no_webgl(base)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="http://localhost:8000")
    args = ap.parse_args()
    try:
        asyncio.run(main(args.base.rstrip("/")))
    except Exception as e:
        report("smoke run", False, repr(e))
    failed = results.count(False)
    print(f"\n{len(results) - failed}/{len(results)} checks passed")
    sys.exit(1 if failed or not results else 0)
