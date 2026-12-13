"""Capture README screenshots and a tab-switching GIF of the running dashboard.

Usage: start the dashboard (python -m streamlit run app/streamlit_app.py --server.address localhost),
then run: python scripts/capture_screenshots.py docs/screenshots
Drives headless Chrome over the DevTools Protocol using tornado's websocket client (already a
Streamlit dependency), so no extra packages are needed."""
import asyncio, base64, io, json, os, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from tornado.websocket import websocket_connect
from PIL import Image

OUT = Path(sys.argv[1])
CHROME = os.environ.get("CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
PROFILE = tempfile.mkdtemp(prefix="mandi-shots-")
W, H = 1400, 1000

proc = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                         f"--window-size={W},{H}", "--remote-debugging-port=9333",
                         f"--user-data-dir={PROFILE}", "about:blank"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def targets():
    for _ in range(50):
        try:
            return json.load(urllib.request.urlopen("http://127.0.0.1:9333/json"))
        except Exception:
            time.sleep(0.2)
    raise RuntimeError("no devtools")


async def main():
    page = [t for t in targets() if t["type"] == "page"][0]
    ws = await websocket_connect(page["webSocketDebuggerUrl"], max_message_size=200_000_000)
    n = 0

    async def cmd(method, **params):
        nonlocal n
        n += 1
        my = n
        await ws.write_message(json.dumps({"id": my, "method": method, "params": params}))
        while True:
            msg = json.loads(await ws.read_message())
            if msg.get("id") == my:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result", {})

    async def js(expr):
        r = await cmd("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        return r.get("result", {}).get("value")

    async def wait_for(expr, timeout=120):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if await js(expr):
                # let Streamlit finish its rerun (no "Running..." status widget)
                for _ in range(60):
                    if not await js("!!document.querySelector('[data-testid=stStatusWidget]')"):
                        break
                    await asyncio.sleep(0.5)
                await asyncio.sleep(2)
                return True
            await asyncio.sleep(0.5)
        raise TimeoutError(expr + ' | PAGE: ' + str(await js('document.body.innerText'))[:1500])

    async def shot(full=False):
        params = {"format": "png"}
        if full:
            h = await js("Math.max(document.body.scrollHeight, ...[...document.querySelectorAll('section, [data-testid=stMain]')].map(e => e.scrollHeight))")
            await cmd("Emulation.setDeviceMetricsOverride", width=W, height=int(h) + 40, deviceScaleFactor=1, mobile=False)
            await asyncio.sleep(1.5)
        r = await cmd("Page.captureScreenshot", **params)
        if full:
            await cmd("Emulation.setDeviceMetricsOverride", width=W, height=H, deviceScaleFactor=1, mobile=False)
        return Image.open(io.BytesIO(base64.b64decode(r["data"]))).convert("RGB")

    await cmd("Page.enable")
    await cmd("Emulation.setDeviceMetricsOverride", width=W, height=H, deviceScaleFactor=1, mobile=False)
    await cmd("Page.navigate", url="http://localhost:8501")
    body = "document.body.innerText"
    await wait_for(f"/Selling at|already the best option|No reports in the last 7 days|Pick a crop/.test({body})")
    frames = []
    img = await shot(full=True); img.save(OUT / "where_to_sell.png"); frames.append(await shot())

    tabs = [("Price alerts", "/Spikes \\(red\\)|No unusual prices/", "price_alerts.png"),
            ("Trends", "/State ranking/", "trends.png")]
    for name, ready, fname in tabs:
        await js(f"[...document.querySelectorAll('[role=tab]')].find(b => b.innerText.includes('{name}')).click()")
        await wait_for(f"{ready}.test({body})")
        if name == "Trends":
            await asyncio.sleep(4)  # charts render after data arrives
        img = await shot(full=True); img.save(OUT / fname)
        frames.append(await shot())
    frames = [f.resize((W * 3 // 4, H * 3 // 4)) for f in frames]
    frames[0].save(OUT / "dashboard.gif", save_all=True, append_images=frames[1:], duration=2500, loop=0, optimize=True)
    ws.close()


try:
    asyncio.run(main())
finally:
    proc.terminate()
