"""Print what the page's own user agent parser makes of the profile.

The site parses the user agent with its own parser and posts the
result to the server, together with the client hints.  The server
compares the two, and the second element of its answer is the rule
the page renders as "Different operating systems".

This script prints the parse -- the operating system, its version,
the device, the engine -- so that a disagreement with the client
hints is visible.

Usage::

    python scripts\\bs_ua_parse.py "<proxy>"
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
    try:
        targets = await client.send("Target.getTargets")
        pages = [
            item for item in targets.get("targetInfos", []) if item.get("type") == "page"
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
        await asyncio.sleep(4.0)
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(12.0)

        raw = await client.evaluate(
            """
            (async () => {
              const out = {};
              const ua = navigator.userAgent;
              out.userAgent = ua;
              out.userAgentData = navigator.userAgentData ? {
                brands: navigator.userAgentData.brands,
                mobile: navigator.userAgentData.mobile,
                platform: navigator.userAgentData.platform
              } : null;
              try {
                out.high = await navigator.userAgentData.getHighEntropyValues([
                  'architecture','bitness','model','platform','platformVersion',
                  'fullVersionList','uaFullVersion','wow64','mobile'
                ]);
              } catch (e) { out.highError = String(e); }

              // The page's own parser lives on the window; the site
              // uses it to turn the user agent into an object.
              const out2 = {};
              for (const key of Object.keys(window)) {
                if (/^ua|parser|uaParser/i.test(key)) {
                  try {
                    const value = window[key];
                    if (value && typeof value.getResult === 'function') {
                      out2[key] = value.getResult();
                    }
                  } catch (e) { out2[key] = 'error: ' + e; }
                }
              }
              out.parsers = out2;
              return JSON.stringify(out, null, 2);
            })()
            """,
            session_id=sid,
        )
        print(raw)
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
