"""Minimal Chrome DevTools Protocol client shared by smoke_ui.py and capture_screenshots.py.

Starts headless Chrome (path from the CHROME environment variable, default: the usual Windows
install path) with a throwaway profile and talks to its first page over a websocket
(`websockets` package). Not a general CDP library: just what the two scripts need."""
import asyncio
import base64
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request

from websockets.asyncio.client import connect

CHROME = os.environ.get("CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")


class Chrome:
    """`async with Chrome(width, height) as page:` gives a connected Page; Chrome is killed on exit."""

    def __init__(self, width=1400, height=1000, port=9333, webgl=True):
        """webgl=False starts Chrome with the GPU disabled and no SwiftShader fallback, so WebGL
        contexts cannot be created (used to check the page copes without a map)."""
        self.width, self.height, self.port = width, height, port
        self.gl_flags = ["--enable-unsafe-swiftshader"] if webgl else ["--disable-gpu", "--disable-software-rasterizer"]
        self.proc = None
        self.profile = None
        self.page = None

    async def __aenter__(self):
        self.profile = tempfile.mkdtemp(prefix="mandi-cdp-")
        self.proc = subprocess.Popen(
            [CHROME, "--headless=new", "--hide-scrollbars", "--no-first-run",
             "--no-default-browser-check", *self.gl_flags,
             f"--window-size={self.width},{self.height}", f"--remote-debugging-port={self.port}",
             f"--user-data-dir={self.profile}", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        target = self._page_target()
        self.page = Page(await connect(target["webSocketDebuggerUrl"], max_size=None))
        await self.page.start()
        await self.page.cmd("Emulation.setDeviceMetricsOverride", width=self.width, height=self.height,
                            deviceScaleFactor=1, mobile=False)
        return self.page

    async def __aexit__(self, *exc):
        try:
            if self.page:
                await self.page.close()
        finally:
            if self.proc:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            shutil.rmtree(self.profile, ignore_errors=True)

    def _page_target(self):
        last = None
        for _ in range(100):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json") as r:
                    pages = [t for t in json.load(r) if t.get("type") == "page"]
                if pages:
                    return pages[0]
            except Exception as e:  # Chrome still starting
                last = e
            time.sleep(0.2)
        raise RuntimeError(f"Chrome DevTools did not come up on port {self.port}: {last}")


class Page:
    """One page session: commands, JS evaluation, event log, screenshots."""

    def __init__(self, ws):
        self.ws = ws
        self.next_id = 0
        self.pending = {}
        self.events = []          # every event received, as (method, params)
        self.inflight = set()     # requestIds of /api/ requests still open
        self.handlers = {}        # event method -> async callback(params), run as a task
        self.reader = None

    async def start(self):
        self.reader = asyncio.create_task(self._read())
        for domain in ("Page", "Runtime", "Log", "Network"):
            await self.cmd(f"{domain}.enable")

    async def close(self):
        if self.reader:
            self.reader.cancel()
        await self.ws.close()

    async def _read(self):
        async for raw in self.ws:
            msg = json.loads(raw)
            if "id" in msg:
                fut = self.pending.pop(msg["id"], None)
                if fut and not fut.done():
                    fut.set_result(msg)
                continue
            method, params = msg.get("method"), msg.get("params", {})
            self.events.append((method, params))
            if method in self.handlers:
                asyncio.create_task(self.handlers[method](params))
            if method == "Network.requestWillBeSent" and "/api/" in params.get("request", {}).get("url", ""):
                self.inflight.add(params["requestId"])
            elif method in ("Network.loadingFinished", "Network.loadingFailed"):
                self.inflight.discard(params.get("requestId"))

    async def cmd(self, method, **params):
        self.next_id += 1
        my = self.next_id
        fut = asyncio.get_running_loop().create_future()
        self.pending[my] = fut
        await self.ws.send(json.dumps({"id": my, "method": method, "params": params}))
        msg = await asyncio.wait_for(fut, 60)
        if "error" in msg:
            raise RuntimeError(f"{method}: {msg['error']}")
        return msg.get("result", {})

    async def js(self, expr):
        r = await self.cmd("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError(f"JS error in {expr[:80]!r}: {r['exceptionDetails'].get('text')}")
        return r.get("result", {}).get("value")

    async def wait_for(self, expr, timeout=60):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if await self.js(expr):
                return True
            await asyncio.sleep(0.25)
        raise TimeoutError(f"timed out waiting for: {expr}")

    async def idle(self, quiet=0.8, timeout=60):
        """Wait until no /api/ request is open, no loading overlay shows, for `quiet` seconds."""
        t0 = time.time()
        calm_since = None
        while time.time() - t0 < timeout:
            busy = bool(self.inflight) or await self.js("!!document.querySelector('.loading, .is-loading')")
            if busy:
                calm_since = None
            elif calm_since is None:
                calm_since = time.time()
            elif time.time() - calm_since >= quiet:
                return
            await asyncio.sleep(0.1)
        raise TimeoutError("page did not become idle")

    async def goto(self, url):
        self.inflight.clear()
        await self.cmd("Page.navigate", url=url)
        await self.wait_for("document.readyState === 'complete'")

    async def reload(self):
        self.inflight.clear()
        await self.cmd("Page.reload", ignoreCache=False)
        await asyncio.sleep(0.3)
        await self.wait_for("document.readyState === 'complete'")

    async def screenshot(self, full=False):
        """PNG screenshot as a PIL image (full=True: the whole scrollable page)."""
        from PIL import Image
        params = {"format": "png"}
        if full:
            params["captureBeyondViewport"] = True
            m = await self.cmd("Page.getLayoutMetrics")
            size = m.get("cssContentSize") or m["contentSize"]
            params["clip"] = {"x": 0, "y": 0, "width": size["width"], "height": size["height"], "scale": 1}
        r = await self.cmd("Page.captureScreenshot", **params)
        return Image.open(io.BytesIO(base64.b64decode(r["data"]))).convert("RGB")

    def problems(self, since=0):
        """Uncaught exceptions and console/log errors received after event index `since`."""
        out = []
        for method, p in self.events[since:]:
            if method == "Runtime.exceptionThrown":
                d = p.get("exceptionDetails", {})
                desc = (d.get("exception") or {}).get("description") or d.get("text")
                out.append(("exception", desc))
            elif method == "Runtime.consoleAPICalled" and p.get("type") == "error":
                out.append(("console.error", " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))))
            elif method == "Log.entryAdded" and p.get("entry", {}).get("level") == "error":
                e = p["entry"]
                out.append((f"log.{e.get('source')}", f"{e.get('text')} {e.get('url', '')}".strip()))
        return out

    def exceptions(self, since=0):
        return [p for p in self.problems(since) if p[0] == "exception"]
