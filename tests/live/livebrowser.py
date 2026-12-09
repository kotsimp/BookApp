"""
livebrowser.py - Headless Chrome through the DevTools protocol for BookApp's live checks: open a page, run JavaScript,
wait for a condition, take a screenshot; the page's uncaught script errors are collected in `errors`.
"""
import asyncio
import base64
import contextlib
import json
import subprocess
import time
from pathlib import Path

import aiohttp

from livelib import CHROME, free_port


class Browser:
    def __init__(self, session: aiohttp.ClientSession, port: int):
        self.s, self.port = session, port
        self.n, self.pending, self.errors = 0, {}, []
        self.ws = None
        self.reader = None

    async def open(self):
        page = None
        for _ in range(150):
            try:
                async with self.s.get(f"http://127.0.0.1:{self.port}/json") as r:
                    page = next((t for t in await r.json() if t.get("type") == "page"), None)
                if page:
                    break
            except Exception:
                pass
            await asyncio.sleep(0.2)
        if not page:
            raise RuntimeError("Chrome did not open a page")
        self.ws = await self.s.ws_connect(page["webSocketDebuggerUrl"], max_msg_size=0)
        self.reader = asyncio.create_task(self._read())
        for domain in ("Runtime.enable", "Page.enable", "Network.enable"):
            await self.cdp(domain)

    async def _read(self):
        async for msg in self.ws:
            d = json.loads(msg.data)
            if "id" in d and d["id"] in self.pending:
                self.pending.pop(d["id"]).set_result(d)
            elif d.get("method") == "Runtime.exceptionThrown":
                det = d["params"]["exceptionDetails"]
                self.errors.append((det.get("exception") or {}).get("description") or det.get("text"))

    async def cdp(self, method: str, **params):
        self.n += 1
        fut = asyncio.get_running_loop().create_future()
        self.pending[self.n] = fut
        await self.ws.send_json({"id": self.n, "method": method, "params": params})
        d = await asyncio.wait_for(fut, 90)
        if "error" in d:
            raise RuntimeError(f"{method}: {d['error']}")
        return d.get("result", {})

    async def js(self, expression: str):
        r = await self.cdp("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if r.get("exceptionDetails"):
            raise RuntimeError(str(r["exceptionDetails"].get("exception", {}).get("description")
                                   or r["exceptionDetails"].get("text")))
        return r.get("result", {}).get("value")

    async def wait(self, expression: str, timeout: float = 30):
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                value = await self.js(expression)
            except Exception:
                value = None
            if value:
                return value
            await asyncio.sleep(0.3)
        return None

    async def go(self, url: str, settle: float = 2.5):
        await self.cdp("Page.navigate", url=url)
        await asyncio.sleep(settle)
        await self.wait("document.readyState === 'complete'", 30)

    async def size(self, width: int, height: int, mobile: bool = False):
        await self.cdp("Emulation.setDeviceMetricsOverride", width=width, height=height,
                       deviceScaleFactor=2 if mobile else 1, mobile=mobile)

    async def shot(self, path: Path):
        data = await self.cdp("Page.captureScreenshot", format="png")
        Path(path).write_bytes(base64.b64decode(data["data"]))


@contextlib.asynccontextmanager
async def chrome(profile_dir: Path):
    """A headless Chrome with its own profile; yields a Browser on its first page."""
    if not CHROME:
        raise RuntimeError("Chrome not found (set CHROME)")
    port = free_port()
    proc = subprocess.Popen([CHROME, "--headless=new", f"--remote-debugging-port={port}", "--no-first-run",
                             "--no-default-browser-check", f"--user-data-dir={profile_dir}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        async with aiohttp.ClientSession() as s:
            b = Browser(s, port)
            await b.open()
            yield b
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
