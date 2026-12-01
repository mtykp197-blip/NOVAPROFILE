"""Find the switch that changes the ``Accept-Language`` header.

The header comes out right in one run and wrong in another, and the
two runs differ only in the switches on the command line.  This script
adds the launcher's switches one at a time and prints the header each
time, so the switch that is responsible can be named.

Usage::

    python scripts\\bs_isolate.py "<proxy>"
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.probe.e2e import DevToolsClient  # noqa: E402

ACCEPT_LANG = "vi-VN,vi,en,ru,uk,be"

SUITES: list[tuple[str, list[str]]] = [
    ("bare", []),
    ("client-hints", ["--client-hints=\"Not)A;Brand\";v=\"55\", \"Chromium\";v=\"138\", \"Google Chrome\";v=\"138\""]),
    ("nova-locale", ["--nova-locale=vi-VN"]),
    ("lang", ["--lang=vi-VN"]),
    ("touch", ["--touch-events=enabled", "--touch-point-count=5"]),
]


async def probe(chrome: str, extra: list[str]) -> str:
    profile = Path(tempfile.mkdtemp(prefix="iso-"))
    port = 9413
    args = [
        chrome,
        "--headless=new",
        f"--remote-debugging-port={port}",
        "--remote-debugging-address=127.0.0.1",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        f"--accept-lang={ACCEPT_LANG}",
        *extra,
        "about:blank",
    ]
    process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url = ""
        for _ in range(60):
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/json/version", timeout=5
                ) as response:
                    ws_url = json.loads(response.read().decode("utf-8"))["webSocketDebuggerUrl"]
                    break
            except Exception:
                await asyncio.sleep(0.5)
        if not ws_url:
            return "could not reach the browser"

        client = DevToolsClient(ws_url, timeout=60)
        await client.connect()
        try:
            target = await client.send("Target.createTarget", {"url": "about:blank"})
            attached = await client.send(
                "Target.attachToTarget",
                {"targetId": target["targetId"], "flatten": True},
            )
            sid = attached.get("sessionId")
            await client.send("Page.enable", session_id=sid)
            await client.send("Runtime.enable", session_id=sid)
            await client.send(
                "Page.navigate", {"url": "https://httpbin.org/headers"}, session_id=sid
            )
            await asyncio.sleep(7)
            raw = await client.evaluate("document.body.innerText", session_id=sid)
            for line in (raw or "").splitlines():
                if "Accept-Language" in line:
                    return line.strip()
            return "(not found)"
        finally:
            await client.close()
    finally:
        process.kill()
        shutil.rmtree(profile, ignore_errors=True)


async def main() -> int:
    from novaprofile.probe.e2e import find_browser

    chrome = find_browser(None)
    print(f"browser: {chrome}")
    for name, extra in SUITES:
        print(f"{name:16s} -> {await probe(chrome, extra)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
