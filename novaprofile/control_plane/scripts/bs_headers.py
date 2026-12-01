"""Read the headers the browser sends with the document itself.

The page describes itself in two places -- in the headers of the
request that fetched it, and in the JavaScript of the page -- and the
two have to agree.  A profile whose ``navigator.languages`` and whose
``Accept-Language`` header disagree is a profile a site can catch at
once.

This script reads the headers of the document's own request and prints
them next to what the page reports.

Usage::

    python scripts\\bs_headers.py "<proxy>"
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

    headers: list[dict] = []

    async def on_event(method: str, params: dict, session_id: str | None) -> None:
        if method != "Network.requestWillBeSent":
            return
        request = params.get("request") or {}
        url = str(request.get("url") or "")
        if "browserscan.net" not in url:
            return
        headers.append(
            {
                "url": url[:90],
                "method": str(request.get("method") or ""),
                "headers": {
                    k: v
                    for k, v in (request.get("headers") or {}).items()
                    if k.lower().startswith(("accept", "sec-ch", "user-agent"))
                },
            }
        )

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
        await asyncio.sleep(10.0)

        print("=== the headers of the requests ===")
        for item in headers[:6]:
            print(f"--- {item['method']} {item['url']}")
            for key, value in item["headers"].items():
                print(f"    {key}: {value}")

        raw = await client.evaluate(
            """
            (() => JSON.stringify({
              languages: navigator.languages,
              language: navigator.language,
              ua: navigator.userAgent,
              uaData: navigator.userAgentData ? {
                platform: navigator.userAgentData.platform,
                mobile: navigator.userAgentData.mobile,
                brands: navigator.userAgentData.brands,
                model: navigator.userAgentData.model,
                platformVersion: navigator.userAgentData.platformVersion,
              } : null,
            }))()
            """,
            session_id=sid,
        )
        print()
        print(f"=== the page's own reading: {raw}")
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
