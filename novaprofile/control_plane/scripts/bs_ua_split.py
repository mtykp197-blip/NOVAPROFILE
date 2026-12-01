"""Print the request headers the browser sends, and the client hints it reads.

The site compares the two halves of the browser's description:

* the *header* user agent and client hints, which the network stack
  sends and the server sees;
* the *JavaScript* user agent and client hints, which the page reads.

A browser whose two halves disagree is a browser that was assembled
rather than installed.  This script prints both halves, side by side,
from the same browser, so that a disagreement is visible without
having to read the server's verdict.

Usage::

    python scripts\\bs_ua_split.py "<proxy>"
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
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
    port = launched.debug_port or int(
        (launched.user_data_dir / "DevToolsActivePort").read_text().splitlines()[0]
    )
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=30) as r:
        ws_url = json.loads(r.read().decode("utf-8"))["webSocketDebuggerUrl"]

    client = DevToolsClient(ws_url, timeout=60)
    await client.connect()

    captured: list[dict[str, str]] = []

    async def on_event(method: str, params: dict, session_id: str | None) -> None:
        if method != "Network.requestWillBeSent":
            return
        request = params.get("request") or {}
        url = str(request.get("url", ""))
        if "browserscan.net" not in url or "/api/" in url:
            return
        captured.append({str(k): str(v) for k, v in (request.get("headers") or {}).items()})

    client.on_event = on_event
    try:
        targets = await client.send("Target.getTargets")
        pages = [
            item
            for item in targets.get("targetInfos", [])
            if item.get("type") == "page"
        ]
        if pages:
            target_id = pages[0].get("targetId")
        else:
            created = await client.send("Target.createTarget", {"url": "about:blank"})
            target_id = created["targetId"]
        attached = await client.send(
            "Target.attachToTarget", {"targetId": target_id, "flatten": True}
        )
        sid = attached.get("sessionId")
        await client.send("Page.enable", session_id=sid)
        await client.send("Runtime.enable", session_id=sid)
        await client.send("Network.enable", session_id=sid)
        await asyncio.sleep(4.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(14.0)

        headers = captured[0] if captured else {}
        if not headers:
            raise RuntimeError("No navigation request headers were captured")

        raw = await client.evaluate(
            """
            (async () => {
              const out = {
                url: location.href,
                secureContext: isSecureContext,
                readyState: document.readyState,
                title: document.title,
                bodyExcerpt: document.body ? document.body.innerText.slice(0, 1200) : ''
              };
              out.jsUserAgent = navigator.userAgent;
              out.jsPlatform = navigator.platform;
              if (navigator.userAgentData) {
                out.jsBrands = navigator.userAgentData.brands;
                out.jsMobile = navigator.userAgentData.mobile;
                out.jsClientHintsPlatform = navigator.userAgentData.platform;
                try {
                  out.jsHigh = await navigator.userAgentData.getHighEntropyValues([
                    'architecture','bitness','model','platform','platformVersion',
                    'fullVersionList','uaFullVersion','wow64','mobile'
                  ]);
                } catch (e) { out.jsHighError = String(e); }
              }
              return JSON.stringify(out, null, 2);
            })()
            """,
            session_id=sid,
        )
        print("=== header side (what the server sees) ===")
        print(json.dumps(headers, indent=2, ensure_ascii=False))
        print()
        print("=== javascript side (what the page reads) ===")
        print(raw)
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
