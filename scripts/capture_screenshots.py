"""Capture the README screenshots and the walkthrough GIF of the running dashboard.

Usage: start the server (python app/server.py) on the full `mandi` database, then run
    python scripts/capture_screenshots.py [docs/screenshots] [--base http://localhost:8000]
Writes where_to_sell_light.png, where_to_sell_dark.png, price_alerts.png (light), trends.png (dark)
and dashboard.gif (where to sell light -> dark -> price alerts -> trends, 2.5 s per frame).
Drives headless Chrome over the DevTools Protocol (scripts/cdp.py)."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp import Chrome  # noqa: E402

W, H = 1400, 900
# The README example: Onion, home market Pimpalgaon Baswant(Saykheda) Apmc, 100 km, variety Unhali.
CROP, HOME_MANDI_ID, RADIUS, VARIETY = "Onion", 2830, 100, "Unhali"
TREND_VARIETY = "Other"


async def choose(page, select_id, text, exact=True):
    """Pick the <option> whose text is `text` (or starts with it) and fire change."""
    test = f"o.textContent === {json.dumps(text)}" if exact else f"o.textContent.startsWith({json.dumps(text)})"
    ok = await page.js(f"""(() => {{
        const s = document.getElementById({json.dumps(select_id)});
        const o = [...s.options].find((o) => {test});
        if (!o) return false;
        s.value = o.value;
        s.dispatchEvent(new Event('change', {{ bubbles: true }}));
        return true;
    }})()""")
    if not ok:
        raise RuntimeError(f"no option {text!r} in #{select_id}")
    await page.idle()


async def set_up_sell(page):
    await choose(page, "sell-crop", CROP)
    label = await page.js(f"""(async () => {{
        const id = document.getElementById('sell-crop').value;
        const list = await (await fetch('/api/markets?commodity_id=' + id)).json();
        const m = list.find((m) => Number(m.mandi_id) === {HOME_MANDI_ID});
        if (!m) return null;
        const i = document.getElementById('sell-market');
        i.value = m.label;
        i.dispatchEvent(new Event('change', {{ bubbles: true }}));
        return m.label;
    }})()""")
    if not label:
        raise RuntimeError(f"mandi {HOME_MANDI_ID} is not listed for {CROP}")
    await page.idle()
    await page.js(f"""(() => {{
        const r = document.getElementById('sell-radius');
        r.value = '{RADIUS}';
        r.dispatchEvent(new Event('input', {{ bubbles: true }}));
        r.dispatchEvent(new Event('change', {{ bubbles: true }}));
    }})()""")
    await page.idle()
    await choose(page, "sell-variety", f"{VARIETY} ·", exact=False)
    hero = await page.js("document.querySelector('#view-sell .hero')?.textContent || ''")
    print(f"home market: {label.strip()} | hero: {hero}")


async def settle(page, seconds=2.5):
    """Wait for data, then for animations, map tiles and the theme transition."""
    await page.idle()
    await asyncio.sleep(seconds)


async def main(out, base):
    out.mkdir(parents=True, exist_ok=True)
    frames = []
    async with Chrome(W, H, port=9333) as page:
        await page.goto(f"{base}/#sell")
        await page.js("localStorage.setItem('mandi-theme', 'light')")
        await page.reload()
        await page.wait_for("!!document.querySelector('#view-sell .hero, #view-sell .sell-hero-slot .message-card')")
        await page.idle()
        await set_up_sell(page)
        await page.wait_for("document.querySelector('.sell-map-note')?.hidden !== false", timeout=20)
        await settle(page, 4)  # map tiles
        (await page.screenshot()).save(out / "where_to_sell_light.png")
        frames.append(await page.screenshot())

        await page.js("document.getElementById('theme-toggle').click()")
        await settle(page, 3)
        (await page.screenshot()).save(out / "where_to_sell_dark.png")
        frames.append(await page.screenshot())

        await page.js("document.querySelector('[data-tab=alerts]').click()")
        await page.wait_for("!!document.querySelector('#view-alerts .alert-card, #view-alerts .alerts-msg .message-card')")
        await settle(page)
        frames.append(await page.screenshot())

        await page.js("document.querySelector('[data-tab=trends]').click()")
        await page.wait_for("document.querySelectorAll('#view-trends canvas').length > 0")
        await page.idle()
        await choose(page, "tr-crop", CROP)
        await choose(page, "tr-variety", TREND_VARIETY)
        await settle(page, 3)  # chart animations
        (await page.screenshot(full=True)).save(out / "trends.png")
        frames.append(await page.screenshot())

        await page.js("document.getElementById('theme-toggle').click()")
        await page.js("document.querySelector('[data-tab=alerts]').click()")
        await settle(page, 2)
        (await page.screenshot()).save(out / "price_alerts.png")  # first rows only

        problems = page.problems()
        if problems:
            print("page reported problems:", problems)

    frames = [f.resize((W * 3 // 4, H * 3 // 4)) for f in frames]
    frames[0].save(out / "dashboard.gif", save_all=True, append_images=frames[1:],
                   duration=2500, loop=0, optimize=True)
    for name in ("where_to_sell_light.png", "where_to_sell_dark.png", "price_alerts.png", "trends.png", "dashboard.gif"):
        print(f"wrote {out / name}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", default="docs/screenshots", type=Path)
    ap.add_argument("--base", default="http://localhost:8000")
    args = ap.parse_args()
    asyncio.run(main(args.out, args.base.rstrip("/")))
