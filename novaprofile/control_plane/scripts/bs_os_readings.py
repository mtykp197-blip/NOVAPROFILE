"""Print everything a page can read about the operating system.

The server's ``isOSCorrect`` verdict is about the *agreement* between
the readings: the user agent, the client hints, the platform, the
model, the screen, the touch points.  This script prints each of
them, so that the reading that does not belong can be named.

Usage::

    python scripts\\bs_os_readings.py "<proxy>"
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

    client = DevToolsClient(ws_url, timeout=60)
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
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(12.0)

        raw = await client.evaluate(
            """
            (async () => {
              const out = {};
              out.ua = navigator.userAgent;
              out.platform = navigator.platform;
              out.vendor = navigator.vendor;
              out.oscpu = navigator.oscpu;
              out.maxTouchPoints = navigator.maxTouchPoints;
              out.languages = navigator.languages;
              out.language = navigator.language;
              out.screen = {
                w: screen.width, h: screen.height,
                aw: screen.availWidth, ah: screen.availHeight,
                dpr: window.devicePixelRatio, x: screen.x, y: screen.y,
                orientation: screen.orientation ? screen.orientation.type : null,
              };
              out.touch = 'ontouchstart' in window;
              out.uaDataLow = navigator.userAgentData ? {
                brands: navigator.userAgentData.brands,
                mobile: navigator.userAgentData.mobile,
                platform: navigator.userAgentData.platform,
              } : null;
              try {
                const hi = await navigator.userAgentData.getHighEntropyValues([
                  'architecture', 'bitness', 'model', 'platformVersion',
                  'uaFullVersion', 'fullVersionList', 'wow64',
                  'formFactors', 'fullVersion',
                ]);
                out.uaDataHigh = hi;
              } catch (e) { out.uaDataHigh = 'ERR ' + e; }
              out.tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
              out.intlLocales = Intl.DateTimeFormat().resolvedOptions().locale;
              return JSON.stringify(out, null, 1);
            })()
            """,
            session_id=sid,
        )
        print(raw if isinstance(raw, str) else str(raw))
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
