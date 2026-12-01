"""Show whether the JS layer runs *before* the page's first script.

The page was navigated to ``about:blank`` and the probe is evaluated there,
so the document is fresh and the layer should have run in it if the layer
runs at all.

Usage::

    python scripts\\bs_layer_timing.py "<proxy>"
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

CHECK = r"""
(() => {
  const out = {};
  out.hasProfile = typeof window.__NOVA_PROFILE__ !== 'undefined';
  out.hasNative = typeof window.__NOVA_NATIVE_SURFACES__ !== 'undefined';
  out.hasMarker = typeof window.__NOVA_LAYER_MARKER__ !== 'undefined';
  out.synthExists = typeof speechSynthesis !== 'undefined';
  if (out.synthExists) {
    const proto = Object.getPrototypeOf(speechSynthesis);
    const desc = Object.getOwnPropertyDescriptor(proto, 'getVoices');
    out.getVoicesOverridden = !!(desc && String(desc.value).includes('__nova'));
    out.voiceCount = speechSynthesis.getVoices().length;
    out.ownGetVoices = Object.prototype.hasOwnProperty.call(speechSynthesis, 'getVoices');
    out.protoChain = [];
    let p = Object.getPrototypeOf(speechSynthesis);
    let d = 0;
    while (p && d < 6) {
      out.protoChain.push({
        ctor: p.constructor && p.constructor.name,
        hasGetVoices: Object.prototype.hasOwnProperty.call(p, 'getVoices'),
        hasGetVoicesOwn: !!Object.getOwnPropertyDescriptor(p, 'getVoices')
      });
      p = Object.getPrototypeOf(p);
      d++;
    }
  }
  out.ua = navigator.userAgent;
  out.platform = navigator.platform;
  out.hardwareConcurrency = navigator.hardwareConcurrency;
  out.maxTouchPoints = navigator.maxTouchPoints;
  out.deviceMemory = navigator.deviceMemory;
  out.speechSynthesisProtoName = speechSynthesis.constructor && speechSynthesis.constructor.name;
  return JSON.stringify(out, null, 2);
})()
"""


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
        raise RuntimeError("the browser did not report a websocket debugger URL")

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

        # -- the layer's own document, before anything navigates -----------
        print("=== the fresh document (about:blank) ===")
        await asyncio.sleep(3.0)
        print(await client.evaluate(CHECK, session_id=sid))

        # -- and the page under test --------------------------------------
        await client.send("Page.navigate", {"url": TARGET}, session_id=sid)
        await asyncio.sleep(12.0)
        print()
        print("=== the page under test ===")
        print(await client.evaluate(CHECK, session_id=sid))
    finally:
        await client.close()
        await asyncio.to_thread(launcher.terminate, config.identity.id)
        shutil.rmtree(launched.user_data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
