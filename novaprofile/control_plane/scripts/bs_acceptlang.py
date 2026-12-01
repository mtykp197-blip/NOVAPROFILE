"""See what Chromium does to an ``--accept-lang`` value.

Chromium parses the switch itself and rewrites it into a header with
quality values.  The profile has to know what comes out, so this
script launches the browser with a switch and prints the header that
goes out on the wire.

Usage::

    python scripts\\bs_acceptlang.py "vi-VN,vi,en,ru,uk,be"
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

from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402


async def probe(accept_lang: str, extra: list[str] | None = None) -> str:
    chrome = find_browser(None)
    profile = Path(tempfile.mkdtemp(prefix="al-"))
    port = 9411
    args = [
        chrome,
        "--headless=new",
        f"--remote-debugging-port={port}",
        "--remote-debugging-address=127.0.0.1",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        f"--accept-lang={accept_lang}",
        *(extra or []),
        "about:blank",
    ]
    process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url = ""
        deadline = 40
        for _ in range(depth if False else 40):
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
                "Page.navigate",
                {"url": "https://www.browserscan.net/"},
                session_id=sid,
            )
            await asyncio.sleep(6)
            raw = await client.evaluate(
                """
                (async () => {
                  const r = await fetch('https://httpbin.org/headers', {cache:'no-store'});
                  return await r.text();
                })()
                """,
                session_id=sid,
            )
            return raw if isinstance(raw, str) else ""
        finally:
            await client.close()
    finally:
        process.kill()
        shutil.rmtree(profile, ignore_errors=True)


async def main() -> int:
    for value in sys.argv[1:] or ["vi-VN,vi,en,ru,uk,be"]:
        print(f"=== --accept-lang={value}")
        print(await probe(value))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
