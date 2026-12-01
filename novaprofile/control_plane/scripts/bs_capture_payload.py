"""Capture what BrowserScan sends to its own scoring endpoint.

The score is decided on the server: the page posts the values it read,
and the server compares them with the ones the IP implies.  The payload
is therefore the thing to look at -- it says which value disagreed.

The capture is done with the protocol's own network events, so the page
itself is untouched.

Usage::

    python scripts\\bs_capture_payload.py "<proxy>"
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novaprofile.probe.browserscan import _proxy_of  # noqa: E402
from novaprofile.probe.e2e import DevToolsClient, find_browser  # noqa: E402

TARGET = "https://www.browserscan.net/"

#: The requests that are interesting: the scoring endpoint and anything
#: that looks like it carries a fingerprint.
INTERESTING = ("/api/", "browserscan")


async def main() -> int:
    proxy_text = sys.argv[1] if len(sys.argv) > 1 else None

    from novaprofile.core.generator import ProfileGenerator
    from novaprofile.launcher.launcher import BrowserLauncher

    proxy = _proxy_of(proxy_text) if proxy_text else None
    config = ProfileGenerator().generate(
        preset_id="pixel-8-pro-android14", master_seed="0" * 64, stratum=0, proxy=proxy
    )

    launcher = BrowserLauncher(chrome_path=find_browser(None))
    launched = launcher.launch(config)

    port = launched.debug_port or 0
    deadline = time.monotonic() + 30.0
    ws_url = ""
    while time.monotonic() < deadline and not ws_url:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json/version", timeout=10
            ) as response:
                ws_url = json.loads(response.read().decode("utf-8")).get(
                    "webSocketDebuggerUrl", ""
                )
        except Exception:  # noqa: BLE001
            await asyncio.sleep(0.5)
    if not ws_url:
        raise RuntimeError("no websocket debugger URL")

    captured: list[tuple[str, str]] = []
    bodies: dict[str, str] = {}

    async def on_event(method: str, params: dict, session_id: str | None) -> None:
        if method == "Network.requestWillBeSent":
            request = params.get("request") or {}
            url = str(request.get("url") or "")
            if any(mark in url for mark in INTERESTING):
                captured.append((url, str(request.get("method") or "")))
                body = request.get("postData")
                if body:
                    bodies[url] = body
        elif method == "Network.getResponseBody":
            pass

    client = DevToolsClient(ws_url, timeout=60)
    client.on_event = on_event
    await client.connect()
    try:
        targets = await client.send("Target.getTargets")
        pages = [
            item for item in targets.get("targetInfos", []) if item.get("type") == "page"
        ]
        target_id = pages[0].get("targetId") if pages else None
        if not target_id:
            created = await client.send("Target.createTarget", {"url": "about:blank"})
            target_id = created["targetId"]
        attached = await client.send(
            "Target.attachToTarget", {"targetId": target_id, "flatten": True}
        )
        sid = attached.get("sessionId")
        await client.send("Page.enable", session_id=sid)
        await client.send("Runtime.enable", session_id=sid)
        await client.send("Network.enable", session_id=sid)

        await asyncio.sleep(6.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(25.0)

        print("=== the requests ===")
        for url, method in captured:
            print(f"  {method:6s} {url[:160]}")

        print()
        print("=== the bodies ===")
        for url, body in bodies.items():
            print(f"--- {url[:160]}")
            print(body[:8000])
            print()

        # The page's own view of the speech engine, at the end.
        raw = await client.evaluate(
            """
            (() => {
              const s = window.speechSynthesis;
              return JSON.stringify({
                voices: s ? s.getVoices().length : -1,
                names: s ? s.getVoices().map(v => v.name) : []
              });
            })()
            """,
            session_id=sid,
        )
        print("=== the speech engine, at the end ===")
        print(raw)
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
